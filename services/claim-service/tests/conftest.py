"""Fixtures for claim-service tests: temp SQLite, in-memory bus, controllable clock, fake policy gateway."""

import uuid
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from claim_service.config import ClaimSettings
from claim_service.domain.entities import CustomerSnapshot
from claim_service.domain.errors import CoverageCheckUnavailable, CustomerServiceUnavailable, PolicyServiceUnavailable
from claim_service.domain.rules import PolicySnapshot
from claim_service.infrastructure.coverage import RagCoverageChecker, RetrievedWording
from claim_service.main import create_app
from insurance_ai.coverage_check import CoverageCheckAgent, PolicyClause
from insurance_shared.clock import business_date
from insurance_shared.messaging import EventEnvelope, InMemoryEventBus
from insurance_shared.security import Role, TokenService, TokenSettings


class FrozenClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    @property
    def today(self) -> date:
        return business_date(self.now)


class FakePolicyGateway:
    def __init__(self) -> None:
        self.policies: dict[str, PolicySnapshot] = {}
        self.down = False
        self.calls: list[str] = []

    def get_policy(self, policy_id: str) -> PolicySnapshot | None:
        self.calls.append(policy_id)
        if self.down:
            raise PolicyServiceUnavailable()
        return self.policies.get(policy_id)


# A tiny stand-in for policy-service's wordings: enough clauses to exercise every verdict (CLM-BR-22).
TEST_CLAUSES: dict[str, list[dict]] = {
    "COMPREHENSIVE": [
        {"clause_id": "OD-1", "section": "COVER", "title": "Accidental damage", "categories": ["COLLISION"],
         "text": "Loss or damage by accidental external means such as collision with a pole or wall."},
        {"clause_id": "OD-3", "section": "COVER", "title": "Theft", "categories": ["THEFT"],
         "text": "Loss of the vehicle by theft or burglary."},
        {"clause_id": "EX-1", "section": "EXCLUSION", "title": "Driving under the influence",
         "triggers": ["drunk", "alcohol"], "text": "No cover while driven under the influence of alcohol."},
        {"clause_id": "CO-1", "section": "CONDITION", "title": "Notice of loss", "text": "Tell us at once."},
    ],
    "THIRD_PARTY": [
        {"clause_id": "TP-1", "section": "COVER", "title": "Third-party injury",
         "categories": ["THIRD_PARTY_LIABILITY"], "text": "Liability for injury to third parties."},
        {"clause_id": "EX-OD", "section": "EXCLUSION", "title": "No own damage",
         "excludes_categories": ["COLLISION", "THEFT", "FIRE"], "text": "Own damage is not covered."},
    ],
}  # fmt: skip


class FakeWordingRetriever:
    """Returns every clause of the policy type (retrieval ranking is tested in policy-service)."""

    def __init__(self) -> None:
        self.down = False
        self.calls: list[dict] = []

    def search(self, *, policy_type: str, query: str, category: str | None, k: int) -> RetrievedWording:
        self.calls.append({"policy_type": policy_type, "query": query, "category": category, "k": k})
        if self.down:
            raise CoverageCheckUnavailable()
        clauses = [PolicyClause.model_validate(c) for c in TEST_CLAUSES[policy_type]][:k]
        return RetrievedWording(f"PW-TEST-{policy_type}", clauses)


class FakeCustomerGateway:
    """customer-service stand-in (CLM-BR-31): status per customer id; ``down`` simulates an outage."""

    def __init__(self) -> None:
        self.statuses: dict[str, str] = {}
        self.kyc: dict[str, str] = {}  # CLM-BR-37: VERIFIED unless set
        self.down = False
        self.calls: list[str] = []

    def get_customer(self, customer_id: str) -> CustomerSnapshot | None:
        self.calls.append(customer_id)
        if self.down:
            raise CustomerServiceUnavailable()
        status = self.statuses.get(customer_id, "ACTIVE")
        if status == "UNKNOWN":
            return None
        return CustomerSnapshot(customer_id, status, date(2024, 1, 10), self.kyc.get(customer_id, "VERIFIED"))


@pytest.fixture
def customer_gateway() -> FakeCustomerGateway:
    return FakeCustomerGateway()


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(datetime(2026, 6, 15, 6, 0, tzinfo=UTC))  # 11:30 IST, 15 Jun 2026


@pytest.fixture
def gateway() -> FakePolicyGateway:
    return FakePolicyGateway()


@pytest.fixture
def wording_retriever() -> FakeWordingRetriever:
    return FakeWordingRetriever()


@pytest.fixture
def settings(tmp_path: Path) -> ClaimSettings:
    return ClaimSettings(env="test", database_url=f"sqlite:///{(tmp_path / 'claim.db').as_posix()}", log_level="INFO")


@pytest.fixture
def client(
    settings: ClaimSettings,
    clock: FrozenClock,
    gateway: FakePolicyGateway,
    wording_retriever: FakeWordingRetriever,
    customer_gateway: FakeCustomerGateway,
) -> Iterator[TestClient]:
    checker = RagCoverageChecker(wording_retriever, CoverageCheckAgent(backend="rules"), top_k=settings.coverage_top_k)
    app = create_app(
        settings, clock=clock, policy_gateway=gateway, coverage_checker=checker, customer_gateway=customer_gateway
    )
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def bus(client: TestClient) -> InMemoryEventBus:
    return client.app.state.publisher


@pytest.fixture
def token(settings: ClaimSettings) -> Callable[..., dict[str, str]]:
    service = TokenService(TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience))

    def _token(role: Role = Role.CUSTOMER, subject: str | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {service.issue(subject or str(uuid.uuid4()), role).access_token}"}

    return _token


CUSTOMER_ID = "cust-1"


@pytest.fixture
def customer(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.CUSTOMER, CUSTOMER_ID)


@pytest.fixture
def adjuster(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.ADJUSTER, "adj-1")


@pytest.fixture
def admin(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.ADMIN, "admin-1")


@pytest.fixture
def add_policy(gateway: FakePolicyGateway) -> Callable[..., PolicySnapshot]:
    def _add(policy_id: str = "pol-1", customer_id: str = CUSTOMER_ID, **overrides: object) -> PolicySnapshot:
        snapshot = PolicySnapshot(
            policy_id=policy_id,
            policy_number=f"POL-2026-{policy_id[-4:].upper():0>8}",
            customer_id=customer_id,
            status="ACTIVE",
            policy_type="COMPREHENSIVE",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
            sum_insured=Decimal("500000.00"),
            vehicle_registration="MH12AB1234",
        )
        gateway.policies[policy_id] = replace(snapshot, **overrides)  # type: ignore[arg-type]
        return gateway.policies[policy_id]

    return _add


def claim_payload(**overrides: object) -> dict:
    payload: dict = {
        "policy_id": "pol-1",
        "incident_date": "2026-06-10",
        "incident_time": "14:30",
        "incident_location": "Baner Road, Pune",
        "description": "While reversing out of the parking lot I collided with a pillar. Rear bumper damaged.",
        "claim_amount": "18000.00",
        "has_witness": True,
    }
    payload.update(overrides)
    return payload


@pytest.fixture
def make_payload() -> Callable[..., dict]:
    return claim_payload


@pytest.fixture
def submit(client: TestClient, customer: dict[str, str], add_policy) -> Callable[..., dict]:  # type: ignore[no-untyped-def]
    add_policy()

    def _submit(headers: dict[str, str] | None = None, **overrides: object) -> dict:
        response = client.post("/api/v1/claims", json=claim_payload(**overrides), headers=headers or customer)
        assert response.status_code == 201, response.text
        return response.json()

    return _submit


@pytest.fixture
def deliver(client: TestClient) -> Callable[..., bool]:
    """Deliver a consumed event straight to the handler (what the RabbitMQ consumer does)."""

    def _deliver(event_type: str, source: str = "test", **data: object) -> bool:
        return client.app.state.claim_service.handle_event(EventEnvelope.create(event_type, source, dict(data)))

    return _deliver


@pytest.fixture
def transition(client: TestClient, adjuster: dict[str, str]) -> Callable[..., object]:
    def _transition(claim_id: str, to_status: str, headers: dict[str, str] | None = None, **body: object):  # type: ignore[no-untyped-def]
        return client.post(
            f"/api/v1/claims/{claim_id}/transitions", json={"to_status": to_status, **body}, headers=headers or adjuster
        )

    return _transition


@pytest.fixture
def make_ready_for_approval(deliver, transition) -> Callable[..., None]:  # type: ignore[no-untyped-def]
    """IN_REVIEW + FIR document (if needed) + fraud assessment with no manual review."""

    def _ready(claim: dict, *, fir_doc: bool = True, requires_manual_review: bool = False) -> None:
        assert transition(claim["id"], "IN_REVIEW").status_code == 200
        if fir_doc:
            deliver(
                "document.validated",
                document_id=str(uuid.uuid4()),
                claim_id=claim["id"],
                doc_type="FIR",
                is_valid=True,
                issues=[],
            )
        deliver(
            "fraud.assessed",
            claim_id=claim["id"],
            risk_score=10,
            risk_level="LOW",
            flags=[],
            requires_manual_review=requires_manual_review,
        )

    return _ready


def days_before(clock: FrozenClock, days: int) -> str:
    return (clock.today - timedelta(days=days)).isoformat()
