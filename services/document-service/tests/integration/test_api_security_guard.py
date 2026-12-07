"""Integration tests: HTTP security guardrails on uploads (SEC-15, DOC-BR-20, AC-DOC-22)."""

import pytest


@pytest.fixture
def settings(settings):  # type: ignore[no-untyped-def]
    return settings.model_copy(update={"ai_rate_limit_per_minute": 2})


def test_body_over_upload_limit_is_413(client, customer, known_claim) -> None:
    known_claim()
    big = b"%PDF-1.4\n" + b"0" * (11 * 1024 * 1024 + 10)
    response = client.post(
        "/api/v1/claims/clm-1/documents",
        files={"file": ("big.pdf", big, "application/pdf")},
        data={"doc_type": "FIR"},
        headers=customer,
    )
    assert response.status_code == 413
    assert response.json()["type"] == "payload_too_large"


def test_json_body_on_upload_route_is_415(client, customer, known_claim) -> None:
    known_claim()
    response = client.post("/api/v1/claims/clm-1/documents", json={"doc_type": "FIR"}, headers=customer)
    assert response.status_code == 415


def test_uploads_are_rate_limited(upload, known_claim, fir) -> None:
    known_claim()
    codes = [upload(fir(fir_number=f"MH/AND/2026/{n}")).status_code for n in range(3)]
    assert codes[-1] == 429
    assert 429 not in codes[:2]
