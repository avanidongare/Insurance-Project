"""Latency smoke tests (NFR-01). In-process, so they catch algorithmic regressions, not network SLOs.

For load testing against a running container use ``tests/performance/locustfile.py``.
"""

import statistics
import time

import pytest

pytestmark = pytest.mark.performance

P95_BUDGET_MS = 300
SAMPLES = 60


def _p95(samples: list[float]) -> float:
    return statistics.quantiles(samples, n=20)[18]


def _timed(fn) -> float:  # type: ignore[no-untyped-def]
    start = time.perf_counter()
    response = fn()
    elapsed = (time.perf_counter() - start) * 1000
    assert response.status_code < 400, response.text
    return elapsed


@pytest.fixture
def customer_client(tmp_path):  # type: ignore[no-untyped-def]
    """Measures latency, so the SEC-15 rate limits (which would answer 429 to 60 logins a minute) are off."""
    from fastapi.testclient import TestClient

    from customer_service.config import CustomerSettings
    from customer_service.main import create_app

    settings = CustomerSettings(
        env="test",
        database_url=f"sqlite:///{(tmp_path / 'customer.db').as_posix()}",
        password_hash_iterations=1_000,
        log_level="WARNING",
        rate_limit_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        yield client


def test_get_profile_and_login_p95_under_budget(customer_client) -> None:
    customer_client.post(
        "/api/v1/customers",
        json={
            "full_name": "Perf User",
            "email": "perf@example.com",
            "phone": "9000000002",
            "date_of_birth": "1980-01-01",
            "password": "Str0ngPassw0rd",
            "address": {"line1": "1 Perf Rd", "city": "Delhi", "state": "DL", "pincode": "110001"},
        },
    )
    creds = {"email": "perf@example.com", "password": "Str0ngPassw0rd"}
    token = customer_client.post("/api/v1/auth/token", json=creds).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = [_timed(lambda: customer_client.get("/api/v1/customers/me", headers=headers)) for _ in range(SAMPLES)]
    login = [_timed(lambda: customer_client.post("/api/v1/auth/token", json=creds)) for _ in range(SAMPLES)]

    assert _p95(me) < P95_BUDGET_MS, f"GET /me p95={_p95(me):.1f}ms"
    assert _p95(login) < P95_BUDGET_MS, f"POST /auth/token p95={_p95(login):.1f}ms"
