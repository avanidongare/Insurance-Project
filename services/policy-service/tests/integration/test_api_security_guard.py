"""Integration tests: HTTP security guardrails (SEC-15, POL-BR-29, AC-POL-30)."""

import pytest


@pytest.fixture
def settings(settings):  # type: ignore[no-untyped-def]
    return settings.model_copy(update={"rate_limit_per_minute": 3})


def test_customer_is_limited_but_system_and_internal_are_not(client, customer, system) -> None:
    codes = [client.get("/api/v1/policies", headers=customer).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert all(client.get("/api/v1/policies", headers=system).status_code != 429 for _ in range(5))
    internal = [client.get("/internal/policies/unknown", headers=system).status_code for _ in range(5)]
    assert 429 not in internal


def test_security_headers(client, customer) -> None:
    response = client.get("/api/v1/policies", headers=customer)
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"
