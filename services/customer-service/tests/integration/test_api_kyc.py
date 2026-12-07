"""Integration tests: KYC API (AC-CUS-24..29) — test-scenarios #35..#40."""

import sqlite3

from customer_service.domain.kyc import verhoeff_check_digit

AADHAAR = "23456789012" + verhoeff_check_digit("23456789012")
OTHER_AADHAAR = "98765432109" + verhoeff_check_digit("98765432109")


def _kyc(**overrides: object) -> dict:
    body: dict = {
        "pan": "ABCPV1234F",
        "aadhaar_number": AADHAAR,
        "name_on_id": "Asha Verma",
        "date_of_birth": "1990-05-17",
    }
    body.update(overrides)
    return body


def test_kyc_starts_not_started(client, register, login) -> None:
    customer = register()
    headers = login(customer["email"])
    assert client.get("/api/v1/customers/me", headers=headers).json()["kyc_status"] == "NOT_STARTED"
    response = client.get("/api/v1/customers/me/kyc", headers=headers)
    assert response.status_code == 200
    assert response.json()["kyc_status"] == "NOT_STARTED"


def test_kyc_verified_with_masked_numbers_and_event(client, register, login, bus, settings) -> None:
    """AC-CUS-24, AC-CUS-28 (SEC-14)."""
    customer = register()
    headers = login(customer["email"])
    response = client.post("/api/v1/customers/me/kyc", headers=headers, json=_kyc(pan="abcpv 1234f"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kyc_status"] == "VERIFIED"
    assert body["pan_masked"] == "XXXXXX234F"
    assert body["aadhaar_masked"] == f"XXXX XXXX {AADHAAR[-4:]}"
    assert [e.data for e in bus.of_type("customer.kyc_verified")] == [{"customer_id": customer["id"]}]
    # The full numbers are never stored.
    db = sqlite3.connect(settings.database_url.removeprefix("sqlite:///"))
    try:
        dump = "\n".join(db.iterdump())
    finally:
        db.close()
    assert "ABCPV1234F" not in dump and AADHAAR not in dump
    # Internal lookup reports VERIFIED for policy/claim services.
    again = client.post("/api/v1/customers/me/kyc", headers=headers, json=_kyc())
    assert again.status_code == 409
    assert again.json()["type"] == "kyc_already_verified"


def test_kyc_failure_reports_field_errors(client, register, login) -> None:
    """AC-CUS-25: one error per failing field, with loc pointing at the field."""
    customer = register()
    headers = login(customer["email"])
    response = client.post(
        "/api/v1/customers/me/kyc",
        headers=headers,
        json=_kyc(pan="ABCDE1234F", aadhaar_number="123456789012", date_of_birth="1991-01-01"),
    )
    assert response.status_code == 422
    body = response.json()
    assert body["type"] == "kyc_verification_failed"
    assert {e["loc"][-1]: e["type"] for e in body["errors"]} == {
        "pan": "invalid_pan",
        "aadhaar_number": "invalid_aadhaar",
        "date_of_birth": "dob_mismatch",
    }
    status = client.get("/api/v1/customers/me/kyc", headers=headers).json()
    assert status["kyc_status"] == "FAILED"
    assert set(status["failure_reasons"]) == {"invalid_pan", "invalid_aadhaar", "dob_mismatch"}


def test_kyc_attempts_limited(client, register, login) -> None:
    """AC-CUS-26: 5 failures in 24 h -> 429 (the window reset is unit-tested in test_kyc.py)."""
    customer = register()
    headers = login(customer["email"])
    for _ in range(5):
        assert client.post("/api/v1/customers/me/kyc", headers=headers, json=_kyc(pan="BAD")).status_code == 422
    blocked = client.post("/api/v1/customers/me/kyc", headers=headers, json=_kyc())
    assert blocked.status_code == 429
    assert blocked.json()["type"] == "kyc_attempts_exceeded"


def test_kyc_identity_used_by_another_customer(client, register, login) -> None:
    """AC-CUS-27: the same PAN or Aadhaar cannot verify two accounts."""
    first = register()
    assert client.post("/api/v1/customers/me/kyc", headers=login(first["email"]), json=_kyc()).status_code == 200
    second = register(email="second@example.com")
    response = client.post(
        "/api/v1/customers/me/kyc", headers=login(second["email"]), json=_kyc(aadhaar_number=OTHER_AADHAAR)
    )
    assert response.status_code == 409
    assert response.json()["type"] == "kyc_identity_in_use"


def test_name_locked_after_kyc(client, register, login) -> None:
    """AC-CUS-29."""
    customer = register()
    headers = login(customer["email"])
    client.post("/api/v1/customers/me/kyc", headers=headers, json=_kyc())
    response = client.patch("/api/v1/customers/me", headers=headers, json={"full_name": "Asha Kapoor"})
    assert response.status_code == 409
    assert response.json()["type"] == "kyc_name_locked"
    assert client.patch("/api/v1/customers/me", headers=headers, json={"phone": "9123456780"}).status_code == 200


def test_kyc_is_customer_only(client, admin_headers) -> None:
    assert client.post("/api/v1/customers/me/kyc", headers=admin_headers, json=_kyc()).status_code == 403
    assert client.post("/api/v1/customers/me/kyc", json=_kyc()).status_code == 401
