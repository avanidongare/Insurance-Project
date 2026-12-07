"""Integration tests: KYC gate on purchase/renew (POL-BR-27, AC-POL-27/28) and access audit (POL-BR-28, AC-POL-29)."""

from datetime import date, timedelta

import pytest

from insurance_shared.security import Role


@pytest.fixture
def subject() -> str:
    return "c0ffee00-0000-4000-8000-000000000001"


def _quote(client, headers, make_quote_payload) -> str:  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/quotes", headers=headers, json=make_quote_payload())
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.mark.parametrize("status", ["NOT_STARTED", "FAILED", None])
def test_purchase_requires_verified_kyc(client, token, kyc, subject, make_quote_payload, status) -> None:
    """AC-POL-27: quotes need no KYC; purchase without VERIFIED KYC -> 403 kyc_required, nothing created."""
    headers = token(Role.CUSTOMER, subject)
    kyc.statuses[subject] = status
    quote_id = _quote(client, headers, make_quote_payload)
    response = client.post("/api/v1/policies", headers=headers, json={"quote_id": quote_id})
    assert response.status_code == 403
    assert response.json()["type"] == "kyc_required"
    assert client.get("/api/v1/policies", headers=headers).json()["total"] == 0
    kyc.statuses[subject] = "VERIFIED"
    assert client.post("/api/v1/policies", headers=headers, json={"quote_id": quote_id}).status_code == 201


def test_purchase_fails_closed_when_customer_service_down(client, token, kyc, subject, make_quote_payload) -> None:
    """AC-POL-28."""
    headers = token(Role.CUSTOMER, subject)
    quote_id = _quote(client, headers, make_quote_payload)
    kyc.unavailable = True
    response = client.post("/api/v1/policies", headers=headers, json={"quote_id": quote_id})
    assert response.status_code == 503
    assert response.json()["type"] == "customer_service_unavailable"


def test_renew_requires_verified_kyc(client, token, kyc, subject, clock, make_quote_payload) -> None:
    headers = token(Role.CUSTOMER, subject)
    quote_id = _quote(client, headers, make_quote_payload)
    policy = client.post("/api/v1/policies", headers=headers, json={"quote_id": quote_id}).json()
    clock.set_today(date.fromisoformat(policy["end_date"]) - timedelta(days=5))
    kyc.statuses[subject] = "FAILED"
    response = client.post(f"/api/v1/policies/{policy['id']}/renew", headers=headers)
    assert response.status_code == 403
    assert response.json()["type"] == "kyc_required"


def test_policy_reads_are_audited(client, token, admin, subject, make_quote_payload) -> None:
    """AC-POL-29."""
    headers = token(Role.CUSTOMER, subject)
    quote_id = _quote(client, headers, make_quote_payload)
    policy = client.post("/api/v1/policies", headers=headers, json={"quote_id": quote_id}).json()
    client.get(f"/api/v1/policies/{policy['id']}", headers=headers)
    page = client.get("/api/v1/access-log", headers=admin, params={"resource_id": policy["id"]}).json()
    actions = {(i["action"], i["actor_id"], i["resource_type"]) for i in page["items"]}
    assert ("create", subject, "policy") in actions
    assert ("read", subject, "policy") in actions
    assert client.get("/api/v1/access-log", headers=headers).status_code == 403
