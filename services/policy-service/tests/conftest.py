"""Fixtures for policy-service tests: temp SQLite, in-memory bus, controllable clock, minted JWTs."""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from insurance_shared.messaging import InMemoryEventBus
from insurance_shared.security import Role, TokenService, TokenSettings
from policy_service.config import PolicySettings
from policy_service.domain.errors import CustomerServiceUnavailable
from policy_service.domain.rules import business_date
from policy_service.main import create_app


class FrozenClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)

    @property
    def today(self) -> date:
        return business_date(self.now)

    def set_today(self, day: date) -> None:
        """Move to 11:30 IST on ``day``."""
        self.now = datetime(day.year, day.month, day.day, 6, 0, tzinfo=UTC)


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(datetime(2026, 6, 15, 6, 0, tzinfo=UTC))  # 11:30 IST, 15 Jun 2026


@pytest.fixture
def settings(tmp_path: Path) -> PolicySettings:
    return PolicySettings(
        env="test",
        database_url=f"sqlite:///{(tmp_path / 'policy.db').as_posix()}",
        expiry_sweep_interval_seconds=0,
        log_level="INFO",
    )


class FakeKycGateway:
    """POL-BR-27 stand-in for customer-service: every customer is VERIFIED unless told otherwise."""

    def __init__(self) -> None:
        self.statuses: dict[str, str | None] = {}
        self.unavailable = False
        self.calls: list[str] = []

    def kyc_status(self, customer_id: str) -> str | None:
        self.calls.append(customer_id)
        if self.unavailable:
            raise CustomerServiceUnavailable()
        return self.statuses.get(customer_id, "VERIFIED")


@pytest.fixture
def kyc() -> FakeKycGateway:
    return FakeKycGateway()


@pytest.fixture
def client(settings: PolicySettings, clock: FrozenClock, kyc: FakeKycGateway) -> Iterator[TestClient]:
    with TestClient(create_app(settings, clock=clock, customer_gateway=kyc)) as test_client:
        yield test_client


@pytest.fixture
def bus(client: TestClient) -> InMemoryEventBus:
    return client.app.state.publisher


@pytest.fixture
def token(settings: PolicySettings) -> Callable[..., dict[str, str]]:
    """Mint a JWT exactly as customer-service would (real wall-clock, so the service clock can move freely)."""
    service = TokenService(TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience))

    def _token(role: Role = Role.CUSTOMER, subject: str | None = None) -> dict[str, str]:
        issued = service.issue(subject or str(uuid.uuid4()), role)
        return {"Authorization": f"Bearer {issued.access_token}"}

    return _token


@pytest.fixture
def customer(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.CUSTOMER)


@pytest.fixture
def adjuster(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.ADJUSTER)


@pytest.fixture
def admin(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.ADMIN)


@pytest.fixture
def system(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.SYSTEM, "claim-service")


def quote_payload(**overrides: object) -> dict:
    payload: dict = {
        "policy_type": "COMPREHENSIVE",
        "vehicle": {
            "registration_number": "MH12AB1234",
            "vehicle_type": "PRIVATE_CAR",
            "make": "Maruti",
            "model": "Swift",
            "manufacture_year": 2023,
            "engine_cc": 1197,
        },
        "idv": "500000.00",
    }
    vehicle_overrides = overrides.pop("vehicle", None)
    if isinstance(vehicle_overrides, dict):
        payload["vehicle"] = payload["vehicle"] | vehicle_overrides
    payload.update(overrides)
    return payload


@pytest.fixture
def make_quote_payload() -> Callable[..., dict]:
    return quote_payload


@pytest.fixture
def new_quote(client: TestClient) -> Callable[..., dict]:
    def _quote(headers: dict[str, str], **overrides: object) -> dict:
        response = client.post("/api/v1/quotes", json=quote_payload(**overrides), headers=headers)
        assert response.status_code == 201, response.text
        return response.json()

    return _quote


@pytest.fixture
def new_policy(client: TestClient, new_quote: Callable[..., dict]) -> Callable[..., dict]:
    def _policy(headers: dict[str, str], start_date: str | None = None, **quote_overrides: object) -> dict:
        quote = new_quote(headers, **quote_overrides)
        body = {"quote_id": quote["id"]} | ({"start_date": start_date} if start_date else {})
        response = client.post("/api/v1/policies", json=body, headers=headers)
        assert response.status_code == 201, response.text
        return response.json()

    return _policy
