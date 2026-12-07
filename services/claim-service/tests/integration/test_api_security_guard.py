"""Integration tests: HTTP security guardrails on the AI routes (SEC-15, CLM-BR-41, AC-CLM-47)."""

import pytest

from insurance_shared.security.principal import Role


@pytest.fixture
def settings(settings):  # type: ignore[no-untyped-def]
    return settings.model_copy(update={"ai_rate_limit_per_minute": 2})


def test_claim_submission_is_limited_per_customer(client, customer, token, add_policy, make_payload) -> None:
    add_policy()
    assert client.post("/api/v1/claims", json=make_payload(), headers=customer).status_code == 201
    client.post("/api/v1/claims", json=make_payload(), headers=customer)  # duplicate (409): still counts
    blocked = client.post("/api/v1/claims", json=make_payload(incident_location="Elsewhere"), headers=customer)
    assert blocked.status_code == 429
    assert blocked.json()["type"] == "rate_limited"
    assert "retry-after" in blocked.headers

    mine = client.get("/api/v1/claims", headers=customer).json()
    assert mine["total"] == 1  # the blocked request created nothing

    other = token(Role.CUSTOMER, "cust-2")
    assert client.post("/api/v1/claims", json=make_payload(), headers=other).status_code != 429


def test_coverage_and_decision_reruns_share_the_ai_bucket(client, adjuster, submit) -> None:
    claim = submit()
    codes = [
        client.post(f"/api/v1/claims/{claim['id']}/coverage", headers=adjuster).status_code,
        client.post(f"/api/v1/claims/{claim['id']}/decision-recommendation", headers=adjuster).status_code,
        client.post(f"/api/v1/claims/{claim['id']}/coverage", headers=adjuster).status_code,
    ]
    assert codes[-1] == 429
    assert 429 not in codes[:2]
    assert client.get(f"/api/v1/claims/{claim['id']}", headers=adjuster).status_code == 200
