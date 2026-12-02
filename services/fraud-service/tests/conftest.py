"""Fixtures for fraud-service tests: temp DB, in-memory bus, controllable clock, claim.submitted feeder, JWTs."""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fraud_service.config import FraudSettings
from fraud_service.main import create_app
from insurance_shared.messaging import EventEnvelope, InMemoryEventBus
from insurance_shared.security import Role, TokenService, TokenSettings


class FrozenClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def claim_data(**overrides: object) -> dict:
    """claim.submitted payload as claim-service publishes it (a clean, low-risk claim by default)."""
    data: dict = {
        "claim_id": f"clm-{uuid.uuid4().hex[:8]}",
        "claim_number": "CLM-2026-0000AB12",
        "customer_id": "cust-1",
        "policy_id": "pol-1",
        "policy_number": "POL-2026-00000001",
        "policy_type": "COMPREHENSIVE",
        "vehicle_registration": "MH12AB1234",
        "amount": "18000.00",
        "sum_insured": "500000.00",
        "policy_start_date": "2024-06-01",
        "incident_date": "2026-09-10",
        "incident_time": "14:30",
        "reported_date": "2026-09-11",
        "fir_number": None,
        "has_witness": True,
        "prior_claims_12m": 0,
        "description": "Collided with a pillar while parking, bumper damaged.",
        "category": "COLLISION",
        "severity": "LOW",
    }
    data.update(overrides)
    return data


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(datetime(2026, 9, 12, 6, 0, tzinfo=UTC))


@pytest.fixture
def settings(tmp_path: Path) -> FraudSettings:
    return FraudSettings(env="test", database_url=f"sqlite:///{(tmp_path / 'fraud.db').as_posix()}", log_level="INFO")


@pytest.fixture
def client(settings: FraudSettings, clock: FrozenClock) -> Iterator[TestClient]:
    with TestClient(create_app(settings, clock=clock)) as test_client:
        yield test_client


@pytest.fixture
def bus(client: TestClient) -> InMemoryEventBus:
    return client.app.state.publisher


@pytest.fixture
def token(settings: FraudSettings) -> Callable[..., dict[str, str]]:
    service = TokenService(TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience))

    def _token(role: Role = Role.ADJUSTER, subject: str | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {service.issue(subject or str(uuid.uuid4()), role).access_token}"}

    return _token


@pytest.fixture
def adjuster(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.ADJUSTER, "adj-1")


@pytest.fixture
def customer(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.CUSTOMER, "cust-1")


@pytest.fixture
def make_claim_data() -> Callable[..., dict]:
    return claim_data


@pytest.fixture
def submit_claim(client: TestClient) -> Callable[..., dict]:
    """Deliver claim.submitted to fraud-service; returns the payload."""

    def _submit(**overrides: object) -> dict:
        data = claim_data(**overrides)
        assert client.app.state.fraud_service.handle_event(
            EventEnvelope.create("claim.submitted", "claim-service", data)
        )
        return data

    return _submit


@pytest.fixture
def upload_event(client: TestClient) -> Callable[..., EventEnvelope]:
    def _event(claim_id: str, duplicate: bool = True) -> EventEnvelope:
        return EventEnvelope.create(
            "document.uploaded",
            "document-service",
            {
                "document_id": str(uuid.uuid4()),
                "claim_id": claim_id,
                "customer_id": "cust-1",
                "doc_type": "FIR",
                "sha256": "ab" * 32,
                "duplicate_document": duplicate,
            },
        )

    return _event
