"""Use cases for claim-service. Every public method is one transaction."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal

from claim_service import SERVICE_NAME
from claim_service.application.dto import (
    ClaimFilters,
    Page,
    SubmitClaimCommand,
    SupportFacts,
    SupportReply,
    TransitionCommand,
)
from claim_service.application.ports import (
    ClaimClassifier,
    Clock,
    CoverageChecker,
    CustomerGateway,
    DecisionRecommender,
    PolicyGateway,
    SupportResponder,
    UnitOfWork,
)
from claim_service.domain.entities import (
    Claim,
    ClaimStatus,
    Classification,
    CoverageAssessment,
    CustomerSnapshot,
    DecisionFacts,
    DecisionRecord,
    DocumentFact,
    FraudReviewOutcome,
    HistoryEntry,
    new_claim_number,
    new_id,
)
from claim_service.domain.errors import (
    ClaimNotFound,
    CoverageCheckUnavailable,
    CoverageNotAssessed,
    CustomerServiceUnavailable,
    DecisionNotApplicable,
    DecisionNotRecommended,
    DecisionRecommendationUnavailable,
    DuplicateClaim,
    KycRequired,
    PolicyNotFound,
    SupportUnavailable,
)
from claim_service.domain.rules import (
    CoverSummary,
    PolicySnapshot,
    check_available_cover,
    cover_summary,
    fir_required,
    is_late_reported,
    validate_submission,
)
from insurance_shared.clock import business_date
from insurance_shared.messaging.envelope import EventEnvelope
from insurance_shared.security.principal import Principal, Role

logger = logging.getLogger(__name__)
STAFF = (Role.ADJUSTER, Role.ADMIN)
MEDICAL_DOC_TYPES = frozenset({"MEDICAL_REPORT", "HOSPITAL_BILL", "DISCHARGE_SUMMARY"})  # DOC-BR-16


class ClaimApplicationService:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        policy_gateway: PolicyGateway,
        classifier: ClaimClassifier | None,
        clock: Clock,
        fraud_review_amount_threshold: Decimal = Decimal("100000.00"),
        coverage_checker: CoverageChecker | None = None,
        customer_gateway: CustomerGateway | None = None,
        decision_recommender: DecisionRecommender | None = None,
        support_responder: SupportResponder | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._policies = policy_gateway
        self._classifier = classifier
        self._clock = clock
        self._fraud_threshold = fraud_review_amount_threshold
        self._coverage = coverage_checker
        self._customers = customer_gateway
        self._decider = decision_recommender
        self._support = support_responder
        self._handlers: dict[str, Callable[[EventEnvelope, datetime, UnitOfWork], None]] = {
            "fraud.assessed": self._on_fraud_assessed,
            "fraud.review_completed": self._on_fraud_review_completed,
            "document.validated": self._on_document_validated,
            "policy.cancelled": self._on_policy_cancelled,
        }

    @property
    def consumed_event_types(self) -> list[str]:
        return sorted(self._handlers)

    # ------------------------------------------------------------------ submission
    def submit(self, principal: Principal, cmd: SubmitClaimCommand) -> Claim:
        """FR-CLM-01. CLM-BR-01..08, 13, 16, 18, 37, 38."""
        self._ensure_kyc_verified(principal.subject)  # CLM-BR-37: before anything else
        now = self._clock()
        today = business_date(now)
        policy = validate_submission(
            self._policies.get_policy(cmd.policy_id),
            claimant_id=principal.subject,
            incident_date=cmd.incident_date,
            amount=cmd.claim_amount,
            fir_number=cmd.fir_number,
            today=today,
        )
        with self._uow_factory() as uow:  # CLM-BR-38 before any AI call; re-checked below in the write transaction
            check_available_cover(cmd.claim_amount, self._cover(uow, policy))
        claim_id = new_id()
        classification = self._classify(cmd, policy.policy_type, claim_id)
        coverage = self._check_coverage_safely(
            claim_id, cmd.description, classification, policy.policy_type, cmd.claim_amount, now
        )
        with self._uow_factory() as uow:
            if uow.claims.exists_non_rejected(policy.policy_id, cmd.incident_date):
                raise DuplicateClaim()
            check_available_cover(cmd.claim_amount, self._cover(uow, policy))
            claim = Claim(
                id=claim_id,
                claim_number=new_claim_number(today),
                customer_id=principal.subject,
                policy_id=policy.policy_id,
                policy_number=policy.policy_number,
                policy_type=policy.policy_type,
                policy_start_date=policy.start_date,
                policy_end_date=policy.end_date,
                sum_insured=policy.sum_insured,
                vehicle_registration=policy.vehicle_registration,
                incident_date=cmd.incident_date,
                incident_time=cmd.incident_time,
                incident_location=cmd.incident_location,
                description=cmd.description,
                claim_amount=cmd.claim_amount,
                fir_number=cmd.fir_number,
                has_witness=cmd.has_witness,
                injury_involved=cmd.injury_involved,
                reported_date=today,
                late_reported=is_late_reported(cmd.incident_date, today),
                prior_claims_12m=uow.claims.count_for_customer_since(principal.subject, now - timedelta(days=365)),
                fir_required=fir_required(cmd.claim_amount),
                fraud_review_required=cmd.claim_amount > self._fraud_threshold,  # BR-04 (amount part)
                classification=classification,
                created_at=now,
                updated_at=now,
            )
            claim.record_submission(principal.subject)
            uow.claims.add(claim)
            if coverage is not None:
                uow.coverage.save(coverage)
            uow.add_event(
                EventEnvelope.create("claim.submitted", SERVICE_NAME, self._submitted_data(claim), occurred_at=now)
            )
            uow.commit()
        logger.info(
            "claim submitted",
            extra={
                "event": "claim.submitted",
                "claim_id": claim.id,
                "policy_id": claim.policy_id,
                "category": classification.category if classification else None,
                "coverage_verdict": coverage.verdict.value if coverage else None,
            },
        )
        return claim

    def available_cover(self, principal: Principal, policy_id: str) -> CoverSummary:
        """CLM-BR-39: owner CUSTOMER or staff; another customer's policy looks missing (IDOR -> 404)."""
        policy = self._policies.get_policy(policy_id)
        if policy is None or (principal.role is Role.CUSTOMER and policy.customer_id != principal.subject):
            raise PolicyNotFound()
        with self._uow_factory() as uow:
            return self._cover(uow, policy)

    @staticmethod
    def _cover(uow: UnitOfWork, policy: PolicySnapshot) -> CoverSummary:
        approved, pending = uow.claims.cover_totals(policy.policy_id, policy.start_date, policy.end_date)
        return cover_summary(policy, approved, pending)

    def _ensure_kyc_verified(self, customer_id: str) -> None:
        """CLM-BR-37: fails closed — CustomerServiceUnavailable propagates as 503."""
        if self._customers is None:
            raise RuntimeError("KYC check needs a CustomerGateway")
        snapshot = self._customers.get_customer(customer_id)
        if snapshot is None or snapshot.kyc_status != "VERIFIED":
            logger.info("claim blocked: kyc not verified", extra={"customer_id": customer_id})
            raise KycRequired()

    def _classify(self, cmd: SubmitClaimCommand, policy_type: str, claim_id: str) -> Classification | None:
        """CLM-BR-13: advisory — any classifier failure is logged and ignored (BR-13)."""
        if self._classifier is None:
            return None
        try:
            return self._classifier.classify(
                description=cmd.description,
                amount=cmd.claim_amount,
                policy_type=policy_type,
                fir_number=cmd.fir_number,
                claim_id=claim_id,
            )
        except Exception:
            logger.warning("claim classification failed; continuing without AI triage", exc_info=True)
            return None

    def _check_coverage_safely(
        self,
        claim_id: str,
        description: str,
        classification: Classification | None,
        policy_type: str,
        amount: Decimal,
        now: datetime,
    ) -> CoverageAssessment | None:
        """CLM-BR-24: advisory — a retrieval or agent failure never blocks submission (BR-13)."""
        if self._coverage is None:
            return None
        try:
            return self._coverage.check(
                claim_id=claim_id,
                description=description,
                category=classification.category if classification else None,
                policy_type=policy_type,
                amount=amount,
                now=now,
            )
        except Exception:
            logger.warning("coverage check failed; claim stored without an assessment", exc_info=True)
            return None

    @staticmethod
    def _submitted_data(c: Claim) -> dict:
        return {
            "claim_id": c.id,
            "claim_number": c.claim_number,
            "customer_id": c.customer_id,
            "policy_id": c.policy_id,
            "policy_number": c.policy_number,
            "policy_type": c.policy_type,
            "vehicle_registration": c.vehicle_registration,
            "amount": f"{c.claim_amount:.2f}",
            "sum_insured": f"{c.sum_insured:.2f}",
            "policy_start_date": c.policy_start_date.isoformat(),
            "incident_date": c.incident_date.isoformat(),
            "incident_time": c.incident_time,
            "reported_date": c.reported_date.isoformat(),
            "fir_number": c.fir_number,
            "has_witness": c.has_witness,
            "injury_involved": c.injury_involved,
            "prior_claims_12m": c.prior_claims_12m,
            "description": c.description,
            "category": c.classification.category if c.classification else None,
            "severity": c.classification.severity if c.classification else None,
        }

    # ------------------------------------------------------------------ reads
    def list_claims(self, principal: Principal, filters: ClaimFilters, *, limit: int, offset: int) -> Page[Claim]:
        """CLM-BR-14: customers are always scoped to themselves."""
        customer_id = principal.subject if principal.role is Role.CUSTOMER else filters.customer_id
        with self._uow_factory() as uow:
            items, total = uow.claims.list(
                customer_id=customer_id,
                status=filters.status,
                policy_id=filters.policy_id,
                fraud_review_required=filters.fraud_review_required,
                limit=limit,
                offset=offset,
            )
        return Page(items, total, limit, offset)

    def get_claim(self, principal: Principal, claim_id: str) -> Claim:
        with self._uow_factory() as uow:
            return self._load_for(uow, principal, claim_id)

    def support_chat(self, principal: Principal, question: str, claim_id: str | None = None) -> SupportReply:
        """CLM-BR-42..45: answer only from the stored facts of a claim the caller may see (AR-13)."""
        if self._support is None:
            raise SupportUnavailable()
        with self._uow_factory() as uow:
            if claim_id:
                claim = self._load_for(uow, principal, claim_id)
            elif principal.role is Role.CUSTOMER:
                page, _ = uow.claims.list(
                    customer_id=principal.subject,
                    status=None,
                    policy_id=None,
                    fraud_review_required=None,
                    limit=1,
                    offset=0,
                )
                claim = page[0] if page else None
            else:
                claim = None

        if claim is None:
            return SupportReply(False, "I could not find an authorized claim. Include the claim ID and try again.")

        facts = SupportFacts(
            claim_number=claim.claim_number,
            status=claim.status.value,
            fir_required=claim.fir_required,
            fir_document_received=claim.fir_document_received,
            approved_amount=f"{claim.approved_amount:.2f}" if claim.approved_amount is not None else None,
            settlement_reference=claim.settlement_reference,
        )
        outcome = self._support.answer(claim_id=claim.id, question=question, facts=facts)
        return SupportReply(True, outcome.answer, claim.id, claim.status, outcome.ai_backend)

    def get_history(self, principal: Principal, claim_id: str) -> list[HistoryEntry]:
        with self._uow_factory() as uow:
            self._load_for(uow, principal, claim_id)
            return uow.claims.history(claim_id)

    # ------------------------------------------------------------------ coverage check (FR-CLM-07)
    def get_coverage(self, principal: Principal, claim_id: str) -> CoverageAssessment:
        """CLM-BR-25: staff only; customers are refused at the API (403) and see 404 here."""
        if principal.role not in STAFF:
            raise ClaimNotFound()
        with self._uow_factory() as uow:
            self._load_for(uow, principal, claim_id)
            assessment = uow.coverage.get(claim_id)
        if assessment is None:
            raise CoverageNotAssessed()
        return assessment

    def recheck_coverage(self, principal: Principal, claim_id: str) -> CoverageAssessment:
        """CLM-BR-25: re-run retrieval + agent; on failure keep the previous assessment and report 503."""
        if principal.role not in STAFF:
            raise ClaimNotFound()
        with self._uow_factory() as uow:
            claim = self._load_for(uow, principal, claim_id)
        if self._coverage is None:
            raise CoverageCheckUnavailable()
        try:
            assessment = self._coverage.check(
                claim_id=claim.id,
                description=claim.description,
                category=claim.classification.category if claim.classification else None,
                policy_type=claim.policy_type,
                amount=claim.claim_amount,
                now=self._clock(),
            )
        except Exception as exc:
            logger.warning("coverage re-check failed", extra={"claim_id": claim.id}, exc_info=True)
            raise CoverageCheckUnavailable() from exc
        with self._uow_factory() as uow:
            uow.coverage.save(assessment)
            uow.commit()
        logger.info(
            "coverage re-checked",
            extra={"claim_id": claim.id, "verdict": assessment.verdict.value, "actor_id": principal.subject},
        )
        return assessment

    # ------------------------------------------------------------------ adjudication
    def transition(self, principal: Principal, claim_id: str, cmd: TransitionCommand) -> Claim:
        """FR-CLM-04 / CLM-BR-09..12. Role (ADJUSTER/ADMIN) is enforced at the API boundary and re-checked here."""
        if principal.role not in STAFF:
            raise ClaimNotFound()
        now = self._clock()
        with self._uow_factory() as uow:
            claim = self._load_for(uow, principal, claim_id)
            previous = claim.transition(
                cmd.to_status,
                principal.subject,
                now,
                reason=cmd.reason,
                approved_amount=cmd.approved_amount,
                settlement_reference=cmd.settlement_reference,
            )
            recorded_reason = claim.pending_history[-1].reason  # normalised by the entity
            uow.claims.save(claim)
            agreed = self._record_adjuster_decision(uow, claim, now)
            uow.add_event(
                EventEnvelope.create(
                    "claim.status_changed",
                    SERVICE_NAME,
                    {
                        "claim_id": claim.id,
                        "claim_number": claim.claim_number,
                        "customer_id": claim.customer_id,
                        "from_status": previous.value,
                        "to_status": claim.status.value,
                        "reason": recorded_reason,
                        "actor_id": principal.subject,
                    },
                    occurred_at=now,
                )
            )
            uow.commit()
        logger.info(
            "claim transitioned",
            extra={
                "event": "claim.transitioned",
                "claim_id": claim.id,
                "from_status": previous.value,
                "to_status": claim.status.value,
                "actor_id": principal.subject,
                "ai_recommendation_agreed": agreed,
            },
        )
        return claim

    @staticmethod
    def _record_adjuster_decision(uow: UnitOfWork, claim: Claim, now: datetime) -> bool | None:
        """CLM-BR-34: confirm/override audit, in the same transaction as the transition."""
        if claim.status not in (ClaimStatus.APPROVED, ClaimStatus.REJECTED):
            return None
        record = uow.decisions.get(claim.id)
        if record is None:
            return None
        record.record_adjuster_decision(claim.status, now)
        uow.decisions.save(record)
        return record.adjuster_agreed

    # ------------------------------------------------------------------ decision recommendation (FR-CLM-08)
    def get_decision(self, principal: Principal, claim_id: str) -> DecisionRecord:
        """CLM-BR-35: staff only; customers are refused at the API (403) and see 404 here."""
        if principal.role not in STAFF:
            raise ClaimNotFound()
        with self._uow_factory() as uow:
            self._load_for(uow, principal, claim_id)
            record = uow.decisions.get(claim_id)
        if record is None:
            raise DecisionNotRecommended()
        return record

    def recommend_decision(self, principal: Principal, claim_id: str) -> DecisionRecord:
        """CLM-BR-31..34: gather the five inputs, run the agent, store the advisory result. Never changes status."""
        if principal.role not in STAFF:
            raise ClaimNotFound()
        now = self._clock()
        with self._uow_factory() as uow:
            claim = self._load_for(uow, principal, claim_id)
            if claim.status is not ClaimStatus.IN_REVIEW:
                raise DecisionNotApplicable(claim.status.value)
            documents = tuple(uow.documents.list_for_claim(claim.id))
            history = uow.claims.history_summary(
                claim.customer_id, exclude_claim_id=claim.id, since=now - timedelta(days=365)
            )
            coverage = uow.coverage.get(claim.id)
        if self._decider is None:
            raise DecisionRecommendationUnavailable()
        facts = DecisionFacts(claim, self._customer_or_none(claim.customer_id), documents, history, coverage)
        try:
            outcome = self._decider.recommend(facts)
        except Exception as exc:
            logger.warning("decision recommendation failed", extra={"claim_id": claim.id}, exc_info=True)
            raise DecisionRecommendationUnavailable() from exc
        record = DecisionRecord(claim.id, outcome, self._inputs(facts), principal.subject, now)
        with self._uow_factory() as uow:
            uow.decisions.save(record)  # a re-run replaces the previous one, adjuster fields included
            uow.commit()
        logger.info(
            "decision recommended",
            extra={
                "claim_id": claim.id,
                "recommendation": outcome.recommendation.value,
                "reason_codes": [r.code for r in outcome.reasons],
                "ai_backend": outcome.ai_backend,
                "guard_violations": list(outcome.guard_violations),
                "actor_id": principal.subject,
            },
        )
        return record

    def _customer_or_none(self, customer_id: str) -> CustomerSnapshot | None:
        """CLM-BR-31: customer-service down or the customer unknown -> the input is missing, not an error."""
        if self._customers is None:
            return None
        try:
            return self._customers.get_customer(customer_id)
        except CustomerServiceUnavailable:
            return None

    @staticmethod
    def _inputs(f: DecisionFacts) -> dict:
        """CLM-BR-34 audit of what the agent saw (no personal identifiers, no document text)."""
        c = f.claim

        def docs(selected: list[DocumentFact]) -> list[dict]:
            return [{"doc_type": d.doc_type, "is_valid": d.is_valid, "issues": list(d.issues)} for d in selected]

        return {
            "customer": {"status": f.customer.status, "customer_since": f.customer.customer_since.isoformat()}
            if f.customer
            else None,
            "policy": {
                "policy_type": c.policy_type,
                "start_date": c.policy_start_date.isoformat(),
                "end_date": c.policy_end_date.isoformat(),
                "sum_insured": f"{c.sum_insured:.2f}",
                "policy_cancelled": c.policy_cancelled,
            },
            "medical_documents": docs([d for d in f.documents if d.doc_type in MEDICAL_DOC_TYPES]),
            "accident_reports": docs([d for d in f.documents if d.doc_type == "ACCIDENT_REPORT"]),
            "other_documents": docs(
                [d for d in f.documents if d.doc_type not in MEDICAL_DOC_TYPES and d.doc_type != "ACCIDENT_REPORT"]
            ),
            "claim_history": {
                "total": f.history.total,
                "last_12_months": f.history.last_12_months,
                "rejected": f.history.rejected,
                "confirmed_fraud": f.history.confirmed_fraud,
            },
        }

    # ------------------------------------------------------------------ consumed events
    def handle_event(self, event: EventEnvelope) -> bool:
        """CLM-BR-17: idempotent dispatch. Returns False for duplicates; raises for unknown claims (retry/DLQ)."""
        handler = self._handlers.get(event.event_type)
        if handler is None:
            logger.warning("unexpected event type ignored", extra={"event_type": event.event_type})
            return False
        now = self._clock()
        with self._uow_factory() as uow:
            if uow.processed_events.exists(event.event_id):
                logger.info("duplicate event ignored", extra={"event_id": event.event_id})
                return False
            handler(event, now, uow)
            uow.processed_events.add(event.event_id, event.event_type, now)
            uow.commit()
        return True

    @staticmethod
    def _require(uow: UnitOfWork, claim_id: str) -> Claim:
        claim = uow.claims.get(claim_id)
        if claim is None:
            raise ClaimNotFound()
        return claim

    def _on_fraud_assessed(self, event: EventEnvelope, now: datetime, uow: UnitOfWork) -> None:
        d = event.data
        claim = self._require(uow, d["claim_id"])
        claim.record_fraud_assessment(
            int(d["risk_score"]),
            str(d["risk_level"]),
            list(d.get("flags", [])),
            bool(d["requires_manual_review"]),
            event.occurred_at,
            assessment_version=int(d.get("assessment_version", 1)),
        )
        uow.claims.save(claim)
        logger.info(
            "fraud assessment recorded",
            extra={
                "claim_id": claim.id,
                "risk_score": claim.fraud_risk_score,
                "fraud_review_required": claim.fraud_review_required,
            },
        )

    def _on_fraud_review_completed(self, event: EventEnvelope, now: datetime, uow: UnitOfWork) -> None:
        claim = self._require(uow, event.data["claim_id"])
        claim.record_fraud_review(
            FraudReviewOutcome(event.data["outcome"]), now, int(event.data.get("assessment_version", 1))
        )
        uow.claims.save(claim)

    def _on_document_validated(self, event: EventEnvelope, now: datetime, uow: UnitOfWork) -> None:
        d = event.data
        claim = self._require(uow, d["claim_id"])
        uow.documents.upsert(  # CLM-BR-30: every type; the latest outcome per document wins
            DocumentFact(
                document_id=str(d["document_id"]),
                claim_id=claim.id,
                doc_type=str(d["doc_type"]),
                is_valid=d.get("is_valid") is True,
                issues=tuple(str(i) for i in d.get("issues", [])),
                validated_at=event.occurred_at,
            )
        )
        if d.get("doc_type") == "FIR" and d.get("is_valid") is True and not claim.fir_document_received:
            claim.record_fir_document(now)
            uow.claims.save(claim)

    def _on_policy_cancelled(self, event: EventEnvelope, now: datetime, uow: UnitOfWork) -> None:
        for claim in uow.claims.open_for_policy(event.data["policy_id"]):
            if claim.mark_policy_cancelled(now):
                uow.claims.save(claim)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _load_for(uow: UnitOfWork, principal: Principal, claim_id: str) -> Claim:
        """CLM-BR-14: owner or staff; anyone else gets 404."""
        claim = uow.claims.get(claim_id)
        if claim is None:
            raise ClaimNotFound()
        if principal.role in STAFF or (principal.role is Role.CUSTOMER and claim.customer_id == principal.subject):
            return claim
        raise ClaimNotFound()
