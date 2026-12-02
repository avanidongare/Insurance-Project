from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from policy_service.domain.entities import Vehicle
from policy_service.domain.pricing import PolicyType


@dataclass(frozen=True, slots=True)
class CreateQuoteCommand:
    policy_type: PolicyType
    vehicle: Vehicle
    idv: Decimal | None


@dataclass(frozen=True, slots=True)
class LifecyclePolicy:
    """Configurable lifecycle parameters (POL-BR-05, 06, 10, 11)."""

    quote_validity_days: int = 7
    max_start_delay_days: int = 30
    renewal_window_days: int = 30
    renewal_grace_days: int = 90


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True, slots=True)
class PurchaseCommand:
    quote_id: str
    start_date: date | None = None
