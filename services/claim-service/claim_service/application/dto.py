from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from claim_service.domain.entities import ClaimStatus


@dataclass(frozen=True, slots=True)
class SubmitClaimCommand:
    policy_id: str
    incident_date: date
    incident_time: str | None
    incident_location: str
    description: str
    claim_amount: Decimal
    fir_number: str | None
    has_witness: bool = False
    injury_involved: bool = False  # CLM-BR-29


@dataclass(frozen=True, slots=True)
class TransitionCommand:
    to_status: ClaimStatus
    reason: str | None = None
    approved_amount: Decimal | None = None
    settlement_reference: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimFilters:
    status: ClaimStatus | None = None
    policy_id: str | None = None
    customer_id: str | None = None
    fraud_review_required: bool | None = None


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True, slots=True)
class SupportFacts:
    """CLM-BR-42: the only claim facts the Customer Support Agent may use. Nothing personal."""

    claim_number: str
    status: str
    fir_required: bool
    fir_document_received: bool
    approved_amount: str | None
    settlement_reference: str | None


@dataclass(frozen=True, slots=True)
class SupportOutcome:
    answer: str
    intent: str
    ai_backend: str  # CLM-BR-44: the backend whose text is shown (provider, rules, rules-fallback)
    guard_violations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SupportReply:
    answered: bool
    answer: str
    claim_id: str | None = None
    status: ClaimStatus | None = None
    ai_backend: str | None = None
