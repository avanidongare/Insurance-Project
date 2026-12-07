"""Claim Decision Agent — see agent.md.

Recommends ACCEPT / REJECT / REFER for a claim in review. Advisory only (BR-13): an adjuster decides.
``conditions`` evaluates CLM-BR-32 deterministically; the rules backend is built on it, and the same conditions bound
any LLM answer (CLM-BR-33), so an LLM can only ever be more cautious than the rules.
"""

import json
from decimal import Decimal
from pathlib import Path

from insurance_ai.base import (
    AgentResponse,
    JSONLLMClient,
    ResponseMetadata,
    cost_usd,
    default_llm_client,
    llm_backend_name,
    load_prompt,
    resolve_backend,
    timed,
    wrap_untrusted,
)
from insurance_ai.claim_classification.schemas import ClaimCategory
from insurance_ai.claim_decision.schemas import (
    REFER_GRADE,
    REJECT_GRADE,
    ClaimDecision,
    ClaimDecisionInput,
    DecisionReason,
    DocumentFact,
    MissingInformation,
    ReasonCode,
    Recommendation,
)
from insurance_ai.coverage_check.schemas import CoverageVerdict
from insurance_ai.document_validation.schemas import MEDICAL_DOCUMENT_TYPES, DocumentType

COMPONENT = "claim_decision"
_DIR = Path(__file__).parent

ACCIDENT_REPORT_AMOUNT = Decimal("50000.00")  # same line as BR-02's FIR threshold
ACCIDENT_REPORT_CATEGORIES = frozenset({ClaimCategory.COLLISION, ClaimCategory.THIRD_PARTY_LIABILITY})
FREQUENT_CLAIMS = 3  # fraud indicator FREQUENT_CLAIMS (context/insurance-domain.md)
HIGH_AMOUNT_RATIO = Decimal("0.80")
HIGH_RISK_SCORE = 70  # BR-04 default


def accident_report_expected(data: ClaimDecisionInput) -> bool:
    """CLM-BR-32: injuries, or a sizeable collision / third-party claim, need an accident report."""
    return data.injury_involved or (
        data.category in ACCIDENT_REPORT_CATEGORIES and data.claim_amount > ACCIDENT_REPORT_AMOUNT
    )


def _status(docs: list[DocumentFact]) -> str | None:
    """'valid' if any document of the group is valid, 'invalid' if all recorded ones are invalid, None if none."""
    if not docs:
        return None
    return "valid" if any(d.is_valid for d in docs) else "invalid"


def _issues(docs: list[DocumentFact]) -> str:
    codes = sorted({i for d in docs for i in d.issues})
    return f" ({', '.join(codes)})" if codes else ""


def conditions(data: ClaimDecisionInput) -> tuple[list[DecisionReason], list[MissingInformation]]:
    """Every CLM-BR-32 condition that holds for this claim, with a plain-language detail (no personal data)."""
    reasons: list[DecisionReason] = []
    missing: list[MissingInformation] = []

    def add(code: ReasonCode, detail: str, need: MissingInformation | None = None) -> None:
        reasons.append(DecisionReason(code=code, detail=detail[:200]))
        if need is not None and need not in missing:
            missing.append(need)

    # Fraud assessment and review (BR-04)
    fraud = data.fraud
    if fraud is None:
        add(
            ReasonCode.FRAUD_ASSESSMENT_PENDING,
            "No fraud assessment received yet.",
            MissingInformation.FRAUD_ASSESSMENT,
        )
    else:
        if fraud.review_outcome == "CONFIRMED_FRAUD":
            add(ReasonCode.FRAUD_CONFIRMED, "A fraud reviewer confirmed fraud on this claim.")
        elif fraud.review_required and not fraud.cleared_for_latest:
            add(
                ReasonCode.FRAUD_REVIEW_PENDING,
                f"Fraud review required (risk score {fraud.risk_score}) and not cleared for the latest assessment.",
                MissingInformation.FRAUD_REVIEW,
            )
        if fraud.risk_score >= HIGH_RISK_SCORE or fraud.risk_level == "HIGH":
            flags = f"; flags {', '.join(sorted(fraud.flags))}" if fraud.flags else ""
            add(ReasonCode.HIGH_FRAUD_RISK, f"Fraud risk score {fraud.risk_score} ({fraud.risk_level}){flags}.")
        elif fraud.risk_level == "LOW":
            add(ReasonCode.LOW_FRAUD_RISK, f"Fraud risk score {fraud.risk_score} (LOW).")
        if fraud.review_outcome == "CLEARED" and fraud.cleared_for_latest:
            add(ReasonCode.FRAUD_REVIEW_CLEARED, "A fraud reviewer cleared the latest assessment.")

    # Documents by group (inputs 3 and 5, plus the FIR of BR-02)
    by_type: dict[DocumentType, list[DocumentFact]] = {}
    for doc in data.documents:
        by_type.setdefault(doc.doc_type, []).append(doc)
    firs = by_type.get(DocumentType.FIR, [])
    fir = "valid" if data.fir_document_received else _status(firs)
    if fir == "valid":
        add(ReasonCode.FIR_DOCUMENT_VALID, "A valid FIR document is on file.")
    elif fir == "invalid":
        add(
            ReasonCode.FIR_DOCUMENT_INVALID,
            f"The FIR document failed validation{_issues(firs)}.",
            MissingInformation.FIR_DOCUMENT,
        )
    elif data.fir_required:
        add(
            ReasonCode.FIR_DOCUMENT_MISSING,
            "Claim is above ₹50,000 and no FIR document is on file.",
            MissingInformation.FIR_DOCUMENT,
        )

    medical = [d for t in MEDICAL_DOCUMENT_TYPES for d in by_type.get(t, [])]
    if data.injury_involved:
        state = _status(medical)
        if state == "valid":
            kinds = ", ".join(sorted({d.doc_type.value for d in medical if d.is_valid}))
            add(ReasonCode.MEDICAL_EVIDENCE_VALID, f"Valid medical evidence for the declared injury: {kinds}.")
        elif state == "invalid":
            add(
                ReasonCode.MEDICAL_EVIDENCE_INVALID,
                f"Medical documents failed validation{_issues(medical)}.",
                MissingInformation.MEDICAL_DOCUMENT,
            )
        else:
            add(
                ReasonCode.MEDICAL_EVIDENCE_MISSING,
                "An injury is declared but no medical document is on file.",
                MissingInformation.MEDICAL_DOCUMENT,
            )

    reports = by_type.get(DocumentType.ACCIDENT_REPORT, [])
    state = _status(reports)
    if state == "valid":
        add(ReasonCode.ACCIDENT_REPORT_VALID, "A valid accident report matches the incident date and vehicle.")
    elif state == "invalid":
        add(
            ReasonCode.ACCIDENT_REPORT_INVALID,
            f"The accident report failed validation{_issues(reports)}.",
            MissingInformation.ACCIDENT_REPORT,
        )
    elif accident_report_expected(data):
        add(
            ReasonCode.ACCIDENT_REPORT_MISSING,
            "An accident report is expected for this claim and none is on file.",
            MissingInformation.ACCIDENT_REPORT,
        )

    grouped = {DocumentType.FIR, DocumentType.ACCIDENT_REPORT, *MEDICAL_DOCUMENT_TYPES}
    invalid_other = sorted(t.value for t, docs in by_type.items() if t not in grouped and _status(docs) == "invalid")
    if invalid_other:
        add(ReasonCode.OTHER_DOCUMENT_INVALID, f"Documents failed validation: {', '.join(invalid_other)}.")

    # Customer (input 1)
    if data.customer is None:
        add(
            ReasonCode.CUSTOMER_PROFILE_UNAVAILABLE,
            "Customer account status could not be confirmed.",
            MissingInformation.CUSTOMER_PROFILE,
        )
    elif data.customer.status == "DEACTIVATED":
        add(ReasonCode.CUSTOMER_DEACTIVATED, "The customer's account is deactivated.")

    # Coverage
    coverage = data.coverage
    if coverage is None:
        add(ReasonCode.COVERAGE_UNCLEAR, "No coverage assessment on file.", MissingInformation.COVERAGE_ASSESSMENT)
    elif coverage.verdict is CoverageVerdict.LIKELY_NOT_COVERED and coverage.exclusions_triggered:
        add(
            ReasonCode.COVERAGE_EXCLUSION,
            f"Policy exclusion applies: {', '.join(coverage.exclusions_triggered)}.",
        )
    elif coverage.verdict is CoverageVerdict.LIKELY_COVERED:
        add(ReasonCode.COVERAGE_CONFIRMED, "Coverage check: the policy wording appears to cover the incident.")
    else:
        add(ReasonCode.COVERAGE_UNCLEAR, f"Coverage check verdict is {coverage.verdict.value}.")

    # Previous claim history (input 4)
    history = data.history
    if history.confirmed_fraud:
        add(
            ReasonCode.PRIOR_CONFIRMED_FRAUD,
            f"{history.confirmed_fraud} earlier claim(s) of this customer were confirmed fraud.",
        )
    if history.last_12_months >= FREQUENT_CLAIMS:
        add(ReasonCode.FREQUENT_PRIOR_CLAIMS, f"{history.last_12_months} other claims in the last 12 months.")
    if history.total == 0:
        add(ReasonCode.CLEAN_CLAIM_HISTORY, "No previous claims.")

    # Policy and claim facts (input 2)
    if data.late_reported:
        add(ReasonCode.LATE_REPORTING, "Reported more than 30 days after the incident (BR-07).")
    if data.claim_amount >= HIGH_AMOUNT_RATIO * data.policy.sum_insured:
        add(ReasonCode.HIGH_AMOUNT_RATIO, "Claim amount is at least 80 % of the sum insured.")
    if data.policy.policy_cancelled:
        add(ReasonCode.POLICY_CANCELLED_AFTER_INCIDENT, "Policy was cancelled after the incident; cover for it stands.")
    return reasons, missing


def decide(codes: set[ReasonCode]) -> Recommendation:
    """CLM-BR-32 precedence: REJECT > REFER > ACCEPT."""
    if codes & REJECT_GRADE:
        return Recommendation.REJECT
    if codes & REFER_GRADE:
        return Recommendation.REFER
    return Recommendation.ACCEPT


class ClaimDecisionAgent:
    def __init__(self, backend: str | None = None, llm: JSONLLMClient | None = None) -> None:
        self.backend = resolve_backend(backend)
        self.prompt = load_prompt(_DIR)
        self._llm = llm
        if self.backend == "claude" and self._llm is None:
            self._llm = default_llm_client()  # AI_PROVIDER / AI_MODEL (skill.md AI-PROV-01)

    def recommend(self, data: ClaimDecisionInput) -> AgentResponse[ClaimDecision]:
        backend = llm_backend_name(self._llm, self.backend)
        meta = ResponseMetadata(COMPONENT, backend, self.prompt.version)
        if self.backend == "rules":
            output, meta.latency_ms = timed(lambda: self._recommend_rules(data))
        else:
            output, meta.latency_ms = timed(lambda: self._recommend_llm(data, meta))
        return AgentResponse(output, meta)

    # ------------------------------------------------------------------ rules backend
    @staticmethod
    def _recommend_rules(data: ClaimDecisionInput) -> ClaimDecision:
        reasons, missing = conditions(data)
        codes = {r.code for r in reasons}
        recommendation = decide(codes)
        if recommendation is Recommendation.REJECT:
            deciding = [r for r in reasons if r.code in REJECT_GRADE]
            confidence = 0.9 if ReasonCode.FRAUD_CONFIRMED in codes else 0.75
        elif recommendation is Recommendation.REFER:
            deciding = [r for r in reasons if r.code in REFER_GRADE]
            confidence = 0.8
        else:
            deciding = []
            cautions = codes & {ReasonCode.LATE_REPORTING, ReasonCode.HIGH_AMOUNT_RATIO, ReasonCode.HIGH_FRAUD_RISK}
            confidence = max(0.6, 0.9 - 0.1 * len(cautions))
        if deciding:
            rationale = f"{recommendation.value}: " + " ".join(r.detail for r in deciding)
        else:
            rationale = "ACCEPT: approval guards are met, evidence is valid and coverage applies; no open condition."
        # deciding reasons first, then the informational ones
        ordered = deciding + [r for r in reasons if r not in deciding]
        return ClaimDecision(
            recommendation=recommendation,
            confidence=confidence,
            reasons=ordered[:20],
            missing_information=missing,
            rationale=rationale[:500],
        )

    # ------------------------------------------------------------------ claude backend
    def _recommend_llm(self, data: ClaimDecisionInput, meta: ResponseMetadata) -> ClaimDecision:
        assert self._llm is not None
        facts = data.model_dump(mode="json", exclude={"description"})
        user = self.prompt.user_template.format(
            facts_block=wrap_untrusted("claim_facts", json.dumps(facts, indent=2, sort_keys=True)),
            description_block=wrap_untrusted("claim_description", data.description),
        )
        result = self._llm.complete_json(self.prompt.system, user, ClaimDecision)
        meta.model, meta.input_tokens, meta.output_tokens = result.model, result.input_tokens, result.output_tokens
        meta.cost_usd = cost_usd(result.model, result.input_tokens, result.output_tokens)
        return apply_decision_guard(ClaimDecision.model_validate(result.data), data, meta)


def apply_decision_guard(output: ClaimDecision, data: ClaimDecisionInput, meta: ResponseMetadata) -> ClaimDecision:
    """CLM-BR-33: keep only reasons whose facts hold; never ACCEPT past an open condition; REJECT needs grounds."""
    facts, missing = conditions(data)
    supported = {r.code for r in facts}
    unsupported = [r for r in output.reasons if r.code not in supported]
    if unsupported:
        meta.guard_violations.append(f"unsupported_reason:{len(unsupported)}")
    reasons = [r for r in output.reasons if r.code in supported]
    mentioned = {r.code for r in reasons}
    # Every deciding condition is shown to the adjuster, whatever the model chose to mention.
    reasons += [r for r in facts if r.code in REJECT_GRADE | REFER_GRADE and r.code not in mentioned]

    recommendation, confidence = output.recommendation, output.confidence
    if recommendation is Recommendation.ACCEPT and supported & (REJECT_GRADE | REFER_GRADE):
        meta.guard_violations.append("accept_with_open_condition")
        recommendation, confidence = Recommendation.REFER, min(confidence, 0.5)
    elif recommendation is Recommendation.REJECT and not supported & REJECT_GRADE:
        meta.guard_violations.append("reject_without_grounds")
        recommendation, confidence = Recommendation.REFER, min(confidence, 0.5)
    elif (
        recommendation is Recommendation.REFER
        and not supported & (REJECT_GRADE | REFER_GRADE)
        and any(r.code in REJECT_GRADE | REFER_GRADE for r in unsupported)
        and not any(r.code in REJECT_GRADE | REFER_GRADE for r in reasons)
    ):
        # CLM-BR-33: the REFER rested only on misread facts; a judgement REFER citing no deciding reason is kept.
        meta.guard_violations.append("refer_without_grounds")
        recommendation, confidence = Recommendation.ACCEPT, min(confidence, 0.5)
    return ClaimDecision(
        recommendation=recommendation,
        confidence=confidence,
        reasons=reasons[:20],
        missing_information=list(dict.fromkeys([*missing, *output.missing_information]))[:7],
        rationale=output.rationale,
    )
