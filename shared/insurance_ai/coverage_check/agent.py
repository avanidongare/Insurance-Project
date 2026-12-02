"""Coverage Check Agent (RAG generation step) — see agent.md.

Retrieval happens in policy-service; this agent only reasons over the clauses it is given and must cite them.
"""

import re
from pathlib import Path

from insurance_ai.base import (
    AgentResponse,
    AzureOpenAIJSONClient,
    ClaudeJSONClient,
    ResponseMetadata,
    cost_usd,
    load_prompt,
    resolve_backend,
    timed,
    wrap_untrusted,
)
from insurance_ai.claim_classification.agent import ungrounded_evidence
from insurance_ai.coverage_check.schemas import (
    ClauseSection,
    CoverageAssessment,
    CoverageCheckInput,
    CoverageVerdict,
    PolicyClause,
)

COMPONENT = "coverage_check"
_DIR = Path(__file__).parent
# A trigger preceded (within two words) by a negation does not count: "the driver was not drunk".
_NEGATION = re.compile(r"(?:\bnot|\bnever|\bno|n't)\s+(?:[a-z]+\s+){0,2}$")


def trigger_matches(description: str, triggers: list[str]) -> list[str]:
    """Trigger phrases found un-negated in the description, as the verbatim text that matched."""
    text = description.lower()
    found: list[str] = []
    for phrase in triggers:
        pattern = re.compile(rf"(?<![a-z]){re.escape(phrase.lower())}(?![a-z])")
        for match in pattern.finditer(text):
            if not _NEGATION.search(text[max(0, match.start() - 40) : match.start()]):
                found.append(description[match.start() : match.end()])
                break
    return found


def _ids(clauses: list[PolicyClause]) -> list[str]:
    return list(dict.fromkeys(c.clause_id for c in clauses))


class CoverageCheckAgent:
    def __init__(self, backend: str | None = None, llm: ClaudeJSONClient | AzureOpenAIJSONClient | None = None) -> None:
        self.backend = resolve_backend(backend)
        self.prompt = load_prompt(_DIR)
        self._llm = llm
        if self.backend == "claude" and self._llm is None:
            self._llm = ClaudeJSONClient()

    @property
    def model(self) -> str | None:
        """The LLM in use, or None on the rules backend."""
        return getattr(self._llm, "model", None) if self.backend == "claude" else None

    def assess(self, data: CoverageCheckInput) -> AgentResponse[CoverageAssessment]:
        # Record which LLM service actually answered (e.g. "azure_openai"), not just "an LLM" (CLM-BR-28).
        backend = getattr(self._llm, "backend_name", self.backend) if self.backend == "claude" else self.backend
        meta = ResponseMetadata(COMPONENT, backend, self.prompt.version)
        if self.backend == "rules" or not data.clauses:  # nothing retrieved: no LLM call, nothing to ground on
            output, meta.latency_ms = timed(lambda: self._assess_rules(data))
        else:
            output, meta.latency_ms = timed(lambda: self._assess_llm(data, meta))
        return AgentResponse(output, meta)

    # ------------------------------------------------------------------ rules backend
    def _assess_rules(self, data: CoverageCheckInput) -> CoverageAssessment:
        if not data.clauses:
            return CoverageAssessment(
                verdict=CoverageVerdict.NEEDS_REVIEW,
                confidence=0.3,
                rationale="No policy clauses were retrieved for this claim; check the wording manually.",
            )
        excluded: list[PolicyClause] = []
        evidence: list[str] = []
        by_category = False
        for clause in data.clauses:
            if clause.section is not ClauseSection.EXCLUSION:
                continue
            if data.category is not None and data.category in clause.excludes_categories:
                excluded.append(clause)
                by_category = True
                continue
            phrases = trigger_matches(data.description, clause.triggers)
            if phrases:
                excluded.append(clause)
                evidence.extend(phrases)
        covering = [
            c
            for c in data.clauses
            if c.section is ClauseSection.COVER and data.category is not None and data.category in c.categories
        ]
        if excluded:
            names = "; ".join(f"{c.clause_id} ({c.title})" for c in excluded)
            return CoverageAssessment(
                verdict=CoverageVerdict.LIKELY_NOT_COVERED,
                confidence=0.75 if by_category else 0.65,
                cited_clauses=_ids(covering + excluded),
                exclusions_triggered=_ids(excluded),
                evidence=list(dict.fromkeys(evidence))[:10],
                rationale=f"Exclusion applies: {names}."[:500],
            )
        if covering:
            names = "; ".join(f"{c.clause_id} ({c.title})" for c in covering)
            return CoverageAssessment(
                verdict=CoverageVerdict.LIKELY_COVERED,
                confidence=0.8,
                cited_clauses=_ids(covering),
                rationale=f"{names} covers {data.category.value} claims; no retrieved exclusion matched."[:500],  # type: ignore[union-attr]
            )
        reason = (
            "Claim category is unknown"
            if data.category in (None, "OTHER")
            else f"No retrieved clause covers {data.category.value} claims"  # type: ignore[union-attr]
        )
        return CoverageAssessment(
            verdict=CoverageVerdict.NEEDS_REVIEW, confidence=0.4, rationale=f"{reason}; adjuster review needed."
        )

    # ------------------------------------------------------------------ claude backend
    def _assess_llm(self, data: CoverageCheckInput, meta: ResponseMetadata) -> CoverageAssessment:
        assert self._llm is not None
        clause_text = "\n\n".join(f"[{c.clause_id}] ({c.section.value}) {c.title}\n{c.text}" for c in data.clauses)
        user = self.prompt.user_template.format(
            policy_type=data.policy_type,
            category=data.category.value if data.category else "UNKNOWN",
            claim_amount=f"{data.claim_amount:.2f}",
            clauses_block=wrap_untrusted("policy_clauses", clause_text),
            description_block=wrap_untrusted("claim_description", data.description),
        )
        result = self._llm.complete_json(self.prompt.system, user, CoverageAssessment)
        meta.model, meta.input_tokens, meta.output_tokens = result.model, result.input_tokens, result.output_tokens
        meta.cost_usd = cost_usd(result.model, result.input_tokens, result.output_tokens)
        return apply_grounding_guard(CoverageAssessment.model_validate(result.data), data, meta)


def apply_grounding_guard(
    output: CoverageAssessment, data: CoverageCheckInput, meta: ResponseMetadata
) -> CoverageAssessment:
    """CLM-BR-23: only retrieved clauses may be cited, evidence must be verbatim, verdicts need support."""
    retrieved = {c.clause_id: c for c in data.clauses}
    uncited = [cid for cid in output.cited_clauses if cid not in retrieved]
    if uncited:
        meta.guard_violations.append(f"uncited_clause:{len(uncited)}")
    cited = [cid for cid in dict.fromkeys(output.cited_clauses) if cid in retrieved]

    bad_excl = [
        cid
        for cid in output.exclusions_triggered
        if cid not in retrieved or retrieved[cid].section is not ClauseSection.EXCLUSION
    ]
    if bad_excl:
        meta.guard_violations.append(f"invalid_exclusion:{len(bad_excl)}")
    exclusions = [cid for cid in dict.fromkeys(output.exclusions_triggered) if cid not in bad_excl]
    cited += [cid for cid in exclusions if cid not in cited]

    bad_evidence = ungrounded_evidence(data.description, output.evidence)
    if bad_evidence:
        meta.guard_violations.append(f"ungrounded_evidence:{len(bad_evidence)}")
    evidence = [e for e in output.evidence if e not in bad_evidence]

    verdict = output.verdict
    supported = (
        verdict is CoverageVerdict.NEEDS_REVIEW
        or (verdict is CoverageVerdict.LIKELY_NOT_COVERED and exclusions)
        or (
            verdict is CoverageVerdict.LIKELY_COVERED
            and not exclusions
            and any(retrieved[cid].section is ClauseSection.COVER for cid in cited)
        )
    )
    if not supported:
        meta.guard_violations.append("verdict_without_support")
        verdict = CoverageVerdict.NEEDS_REVIEW
    return CoverageAssessment(
        verdict=verdict,
        confidence=output.confidence if supported else min(output.confidence, 0.4),
        cited_clauses=cited[:12],
        exclusions_triggered=exclusions[:12],
        evidence=evidence[:10],
        rationale=output.rationale,
    )
