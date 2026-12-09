"""Customer Support Agent via the API (CLM-BR-42..45; test scenario 47)."""

from fastapi.testclient import TestClient

from claim_service.config import ClaimSettings
from claim_service.main import create_app
from insurance_shared.security import Role

CHAT = "/api/v1/support/chat"


def test_customer_support_answers_authorized_claim(client, customer, submit) -> None:  # type: ignore[no-untyped-def]
    """AC-CLM-48."""
    claim = submit(claim_amount="75000.00", fir_number="MH/BAN/2026/77")

    status_reply = client.post(
        CHAT, json={"question": "What is the current status?", "claim_id": claim["id"]}, headers=customer
    )
    assert status_reply.status_code == 200
    body = status_reply.json()
    assert body["answered"] is True and body["status"] == "SUBMITTED" and body["ai_backend"] == "rules"
    assert "currently SUBMITTED" in body["answer"]

    fir_reply = client.post(
        CHAT, json={"question": "Is the FIR document received?", "claim_id": claim["id"]}, headers=customer
    )
    assert fir_reply.status_code == 200
    assert "requires an FIR document" in fir_reply.json()["answer"]

    latest = client.post(CHAT, json={"question": "Where is my claim?"}, headers=customer)
    assert latest.json()["claim_id"] == claim["id"]  # no claim_id -> the customer's most recent claim


def test_support_hides_other_customers_claims(client, submit, token) -> None:  # type: ignore[no-untyped-def]
    """AC-CLM-48 / AR-13: IDOR -> 404."""
    claim = submit()
    stranger = token(Role.CUSTOMER, "someone-else")
    reply = client.post(CHAT, json={"question": "What is the status?", "claim_id": claim["id"]}, headers=stranger)
    assert reply.status_code == 404 and reply.json()["type"].endswith("claim_not_found")

    no_claims = client.post(CHAT, json={"question": "What is the status?"}, headers=stranger)
    assert no_claims.status_code == 200 and no_claims.json()["answered"] is False


def test_staff_must_name_the_claim(client, adjuster, submit) -> None:  # type: ignore[no-untyped-def]
    claim = submit()
    assert client.post(CHAT, json={"question": "What is the status?"}, headers=adjuster).json()["answered"] is False
    named = client.post(CHAT, json={"question": "What is the status?", "claim_id": claim["id"]}, headers=adjuster)
    assert named.json()["answered"] is True


def test_support_backend_off_is_503(settings: ClaimSettings, clock, gateway, customer_gateway, customer) -> None:  # type: ignore[no-untyped-def]
    """AC-CLM-51."""
    settings = settings.model_copy(update={"support_ai_backend": "off"})
    app = create_app(
        settings, clock=clock, policy_gateway=gateway, customer_gateway=customer_gateway, coverage_checker=None
    )
    with TestClient(app) as client:
        reply = client.post(CHAT, json={"question": "What is the status?"}, headers=customer)
    assert reply.status_code == 503 and reply.json()["type"].endswith("support_unavailable")
