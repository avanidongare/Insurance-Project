"""Application-layer tests with in-memory fakes (test-scenario #7)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Self

from claim_service.application.dto import SubmitClaimCommand
from claim_service.application.services import ClaimApplicationService
from claim_service.domain.entities import Claim
from claim_service.domain.rules import PolicySnapshot
from insurance_shared.messaging import EventEnvelope
from insurance_shared.security import Principal, Role

NOW = datetime(2026, 6, 15, 6, 0, tzinfo=UTC)
POLICY = PolicySnapshot(
    "p1",
    "POL-2026-00000001",
    "c1",
    "ACTIVE",
    "COMPREHENSIVE",
    date(2026, 1, 1),
    date(2026, 12, 31),
    Decimal("500000.00"),
    "MH12AB1234",
)


class FakeClaims:
    def __init__(self) -> None:
        self.saved: dict[str, Claim] = {}

    def exists_non_rejected(self, policy_id: str, incident_date: date) -> bool:
        return False

    def count_for_customer_since(self, customer_id: str, since: datetime) -> int:
        return 0

    def add(self, claim: Claim) -> None:
        self.saved[claim.id] = claim


class FakeUow:
    def __init__(self, claims: FakeClaims) -> None:
        self.claims = claims
        self.events: list[EventEnvelope] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def add_event(self, event: EventEnvelope) -> None:
        self.events.append(event)

    def commit(self) -> None:
        return None


class ExplodingClassifier:
    def classify(self, **_: object) -> None:
        raise TimeoutError("model unavailable")


class StaticGateway:
    def get_policy(self, policy_id: str) -> PolicySnapshot:
        return POLICY


def test_classifier_failure_is_non_blocking() -> None:
    """CLM-BR-13 / BR-13: AI is advisory; an outage never blocks a submission."""
    claims = FakeClaims()
    uow = FakeUow(claims)
    service = ClaimApplicationService(lambda: uow, StaticGateway(), ExplodingClassifier(), clock=lambda: NOW)  # type: ignore[arg-type,return-value]
    claim = service.submit(
        Principal("c1", Role.CUSTOMER),
        SubmitClaimCommand(
            "p1",
            date(2026, 6, 10),
            None,
            "Pune",
            "Rear-ended at a signal, boot damaged badly.",
            Decimal("60000.00"),
            "FIR/22",
        ),
    )
    assert claim.classification is None
    assert claim.fir_required is True  # business rule unaffected by the AI outage
    assert [e.event_type for e in uow.events] == ["claim.submitted"]
    assert uow.events[0].data["category"] is None
