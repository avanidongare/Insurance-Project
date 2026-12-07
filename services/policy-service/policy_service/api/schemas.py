"""Request/response models — specs/api-spec.md."""

from dataclasses import asdict
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints, model_validator

from policy_service.domain.assistant import AssistantReply, ChatRole, ChatTurn
from policy_service.domain.entities import HistoryEntry, Policy, Quote, Vehicle
from policy_service.domain.pricing import MAX_IDV, MIN_IDV, PolicyType, Premium, VehicleType
from policy_service.domain.rules import MIN_MANUFACTURE_YEAR, normalize_registration
from policy_service.domain.wording import ClausePassage, WordingSearchResult

MoneyOut = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]
Registration = Annotated[str, Field(max_length=20), AfterValidator(normalize_registration)]
Name50 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


def _not_future_year(year: int) -> int:
    if year > datetime.now(UTC).year:
        raise ValueError("manufacture_year cannot be in the future")
    return year


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VehicleIn(_Request):
    registration_number: Registration
    vehicle_type: VehicleType
    make: Name50
    model: Name50
    manufacture_year: Annotated[int, Field(ge=MIN_MANUFACTURE_YEAR), AfterValidator(_not_future_year)]
    engine_cc: int = Field(ge=50, le=8000)

    def to_domain(self) -> Vehicle:
        return Vehicle(
            self.registration_number, self.vehicle_type, self.make, self.model, self.manufacture_year, self.engine_cc
        )


class CreateQuoteRequest(_Request):
    policy_type: PolicyType
    vehicle: VehicleIn
    idv: Decimal | None = Field(default=None, ge=MIN_IDV, le=MAX_IDV, decimal_places=2)

    @model_validator(mode="after")
    def _idv_required_for_comprehensive(self) -> Self:
        """POL-BR-02."""
        if self.policy_type is PolicyType.COMPREHENSIVE and self.idv is None:
            raise ValueError("idv is required for COMPREHENSIVE policies")
        return self


class PurchasePolicyRequest(_Request):
    quote_id: Annotated[str, StringConstraints(min_length=1, max_length=36)]
    start_date: date | None = None


class CancelPolicyRequest(_Request):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


class VehicleOut(BaseModel):
    registration_number: str
    vehicle_type: VehicleType
    make: str
    model: str
    manufacture_year: int
    engine_cc: int

    @classmethod
    def of(cls, v: Vehicle) -> "VehicleOut":
        return cls(
            registration_number=v.registration_number,
            vehicle_type=v.vehicle_type,
            make=v.make,
            model=v.model,
            manufacture_year=v.manufacture_year,
            engine_cc=v.engine_cc,
        )


class PremiumOut(BaseModel):
    tp_premium: MoneyOut
    od_premium: MoneyOut
    net_premium: MoneyOut
    gst: MoneyOut
    total_premium: MoneyOut

    @classmethod
    def of(cls, p: Premium) -> "PremiumOut":
        return cls(
            tp_premium=p.tp_premium,
            od_premium=p.od_premium,
            net_premium=p.net_premium,
            gst=p.gst,
            total_premium=p.total_premium,
        )


class QuoteResponse(BaseModel):
    id: str
    policy_type: PolicyType
    vehicle: VehicleOut
    idv: MoneyOut | None
    sum_insured: MoneyOut
    premium: PremiumOut
    valid_until: datetime
    created_at: datetime

    @classmethod
    def of(cls, q: Quote) -> "QuoteResponse":
        return cls(
            id=q.id,
            policy_type=q.policy_type,
            vehicle=VehicleOut.of(q.vehicle),
            idv=q.idv,
            sum_insured=q.sum_insured,
            premium=PremiumOut.of(q.premium),
            valid_until=q.valid_until,
            created_at=q.created_at,
        )


class PolicyResponse(BaseModel):
    id: str
    policy_number: str
    customer_id: str
    quote_id: str
    policy_type: PolicyType
    status: Literal["ACTIVE", "EXPIRED", "CANCELLED"]
    vehicle: VehicleOut
    idv: MoneyOut | None
    sum_insured: MoneyOut
    premium: PremiumOut
    inception_date: date
    start_date: date
    end_date: date
    term_number: int
    cancelled_at: datetime | None
    cancellation_reason: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, p: Policy) -> "PolicyResponse":
        return cls(
            id=p.id,
            policy_number=p.policy_number,
            customer_id=p.customer_id,
            quote_id=p.quote_id,
            policy_type=p.policy_type,
            status=p.status.value,
            vehicle=VehicleOut.of(p.vehicle),
            idv=p.idv,
            sum_insured=p.sum_insured,
            premium=PremiumOut.of(p.premium),
            inception_date=p.inception_date,
            start_date=p.start_date,
            end_date=p.end_date,
            term_number=p.term_number,
            cancelled_at=p.cancelled_at,
            cancellation_reason=p.cancellation_reason,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )


class PolicyPage(BaseModel):
    items: list[PolicyResponse]
    total: int
    limit: int
    offset: int


class HistoryEntryResponse(BaseModel):
    action: str
    from_status: str | None
    to_status: str
    actor_id: str
    reason: str | None
    occurred_at: datetime

    @classmethod
    def of(cls, h: HistoryEntry) -> "HistoryEntryResponse":
        return cls(
            action=h.action.value,
            from_status=h.from_status.value if h.from_status else None,
            to_status=h.to_status.value,
            actor_id=h.actor_id,
            reason=h.reason,
            occurred_at=h.occurred_at,
        )


ClaimCategoryName = Literal[
    "COLLISION", "THEFT", "FIRE", "NATURAL_CALAMITY", "VANDALISM", "GLASS_DAMAGE", "THIRD_PARTY_LIABILITY", "OTHER"
]


class WordingSearchRequest(BaseModel):
    """POST /internal/policy-wordings/search (POL-BR-22)."""

    model_config = ConfigDict(extra="forbid")

    policy_type: PolicyType
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
    category: ClaimCategoryName | None = None
    k: int = Field(default=6, ge=1, le=12)


class ClausePassageResponse(BaseModel):
    clause_id: str
    section: Literal["COVER", "EXCLUSION", "CONDITION", "DEDUCTIBLE"]
    title: str
    text: str
    categories: list[str]
    triggers: list[str]
    excludes_categories: list[str]
    score: float

    @classmethod
    def of(cls, p: ClausePassage) -> "ClausePassageResponse":
        c = p.clause
        return cls(
            clause_id=c.clause_id,
            section=c.section.value,
            title=c.title,
            text=c.text,
            categories=list(c.categories),
            triggers=list(c.triggers),
            excludes_categories=list(c.excludes_categories),
            score=p.score,
        )


class WordingSearchResponse(BaseModel):
    policy_type: PolicyType
    wording_version: str
    passages: list[ClausePassageResponse]

    @classmethod
    def of(cls, r: WordingSearchResult) -> "WordingSearchResponse":
        return cls(
            policy_type=r.policy_type,
            wording_version=r.wording_version,
            passages=[ClausePassageResponse.of(p) for p in r.passages],
        )


class InternalPolicyResponse(BaseModel):
    id: str
    policy_number: str
    customer_id: str
    status: Literal["ACTIVE", "EXPIRED", "CANCELLED"]
    policy_type: PolicyType
    start_date: date
    end_date: date
    sum_insured: MoneyOut
    vehicle_registration: str

    @classmethod
    def of(cls, p: Policy) -> "InternalPolicyResponse":
        return cls(
            id=p.id,
            policy_number=p.policy_number,
            customer_id=p.customer_id,
            status=p.status.value,
            policy_type=p.policy_type,
            start_date=p.start_date,
            end_date=p.end_date,
            sum_insured=p.sum_insured,
            vehicle_registration=p.vehicle.registration_number,
        )


class ExpiryJobResponse(BaseModel):
    expired: int


class ProblemDetail(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    instance: str
    correlation_id: str | None = None
    errors: list[dict] | None = None


class HealthResponse(BaseModel):
    status: str
    service: str | None = None


# ---------------------------------------------------------------- policy assistant (POL-BR-30..34)
class ChatTurnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]

    def to_domain(self) -> ChatTurn:
        return ChatTurn(ChatRole(self.role), self.content)


class AssistantChatRequest(BaseModel):
    """POST /api/v1/assistant/chat — exactly one of policy_id / policy_type (POL-BR-30)."""

    model_config = ConfigDict(extra="forbid")

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    policy_id: Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9-]+$")] | None = None
    policy_type: PolicyType | None = None
    history: list[ChatTurnIn] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def _one_scope(self) -> Self:
        if (self.policy_id is None) == (self.policy_type is None):
            raise ValueError("give exactly one of policy_id or policy_type")
        return self


class CitationResponse(BaseModel):
    clause_id: str
    section: Literal["COVER", "EXCLUSION", "CONDITION", "DEDUCTIBLE"]
    title: str
    excerpt: str


class AssistantChatResponse(BaseModel):
    answer: str
    answered: bool
    citations: list[CitationResponse]
    policy_type: PolicyType
    policy_id: str | None
    wording_version: str
    ai_backend: str
    prompt_version: str
    disclaimer: str

    @classmethod
    def of(cls, r: AssistantReply) -> "AssistantChatResponse":
        return cls(
            answer=r.answer,
            answered=r.answered,
            citations=[CitationResponse(**asdict(c)) for c in r.citations],
            policy_type=r.policy_type,
            policy_id=r.policy_id,
            wording_version=r.wording_version,
            ai_backend=r.ai_backend,
            prompt_version=r.prompt_version,
            disclaimer=r.disclaimer,
        )
