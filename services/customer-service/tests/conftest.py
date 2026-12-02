"""Fixtures for customer-service tests: hermetic app with temp SQLite, in-memory bus and a controllable clock."""

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from customer_service.config import CustomerSettings
from customer_service.main import create_app
from insurance_shared.messaging import InMemoryEventBus

ADMIN_EMAIL = "admin@insurer.example.com"
ADMIN_PASSWORD = "Admin-Pass-123"
DEFAULT_PASSWORD = "Str0ngPassw0rd"


class FrozenClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


@pytest.fixture
def clock() -> FrozenClock:
    # Start at real "now" so JWTs issued with this clock pass PyJWT's wall-clock exp/iat checks.
    return FrozenClock(datetime.now(UTC).replace(microsecond=0))


@pytest.fixture
def make_payload() -> Callable[..., dict]:
    return registration_payload


@pytest.fixture
def age_dob() -> Callable[..., str]:
    return dob_for_age


@pytest.fixture
def settings(tmp_path: Path) -> CustomerSettings:
    return CustomerSettings(
        env="test",
        database_url=f"sqlite:///{(tmp_path / 'customer.db').as_posix()}",
        password_hash_iterations=1_000,
        bootstrap_admin_email=ADMIN_EMAIL,
        bootstrap_admin_password=ADMIN_PASSWORD,
        log_level="INFO",
    )


@pytest.fixture
def client(settings: CustomerSettings, clock: FrozenClock) -> Iterator[TestClient]:
    app = create_app(settings, clock=clock)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def bus(client: TestClient) -> InMemoryEventBus:
    return client.app.state.publisher


def registration_payload(**overrides: object) -> dict:
    payload: dict = {
        "full_name": "Asha Verma",
        "email": "asha.verma@example.com",
        "phone": "9876543210",
        "date_of_birth": "1990-05-17",
        "password": DEFAULT_PASSWORD,
        "address": {"line1": "12 MG Road", "city": "Pune", "state": "Maharashtra", "pincode": "411001"},
    }
    payload.update(overrides)
    return payload


def dob_for_age(years: int, today: date, days_offset: int = 0) -> str:
    try:
        anniversary = date(today.year - years, today.month, today.day)
    except ValueError:  # 29 February in a non-leap year
        anniversary = date(today.year - years, today.month, 28)
    return (anniversary + timedelta(days=days_offset)).isoformat()


@pytest.fixture
def register(client: TestClient) -> Callable[..., dict]:
    def _register(**overrides: object) -> dict:
        response = client.post("/api/v1/customers", json=registration_payload(**overrides))
        assert response.status_code == 201, response.text
        return response.json()

    return _register


@pytest.fixture
def login(client: TestClient) -> Callable[[str, str], dict[str, str]]:
    def _login(email: str, password: str = DEFAULT_PASSWORD) -> dict[str, str]:
        response = client.post("/api/v1/auth/token", json={"email": email, "password": password})
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _login


@pytest.fixture
def admin_headers(login: Callable[[str, str], dict[str, str]]) -> dict[str, str]:
    return login(ADMIN_EMAIL, ADMIN_PASSWORD)
