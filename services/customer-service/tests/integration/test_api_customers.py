"""Integration tests: registration and self-service profile (AC-CUS-01..05, 10..14, 22)."""

import sqlite3
from datetime import timedelta

import jwt
import pytest


def test_register_success(client, bus, make_payload) -> None:
    """AC-CUS-01."""
    response = client.post(
        "/api/v1/customers", json=make_payload(email="  Asha.Verma@Example.COM ", phone="+91 98765-43210")
    )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "asha.verma@example.com"
    assert body["phone"] == "+919876543210"
    assert body["status"] == "ACTIVE"
    assert "password" not in body
    assert response.headers["Location"] == f"/api/v1/customers/{body['id']}"
    events = bus.of_type("customer.registered")
    assert len(events) == 1
    assert events[0].data["customer_id"] == body["id"]
    assert events[0].correlation_id is not None


def test_register_duplicate_email(client, register, make_payload) -> None:
    """AC-CUS-02."""
    register(email="a@x.com")
    response = client.post("/api/v1/customers", json=make_payload(email="A@X.com "))
    assert response.status_code == 409
    assert response.json()["type"] == "email_already_registered"
    assert response.headers["content-type"].startswith("application/problem+json")


def test_register_age_boundary(client, clock, make_payload, age_dob) -> None:
    """AC-CUS-03: 1 day short of 18 -> 422 underage_customer; exactly 18 -> 201."""
    today = clock.now.date()
    short = client.post("/api/v1/customers", json=make_payload(date_of_birth=age_dob(18, today, days_offset=1)))
    assert short.status_code == 422
    assert short.json()["type"] == "underage_customer"
    ok = client.post("/api/v1/customers", json=make_payload(date_of_birth=age_dob(18, today)))
    assert ok.status_code == 201


@pytest.mark.parametrize(
    "override",
    [
        {"password": "weakpass"},
        {"password": "nouppercase1"},
        {"phone": "5876543210"},
        {"email": "not-an-email"},
        {"full_name": "R2D2"},
        {"address": {"line1": "x", "city": "Pune", "state": "MH", "pincode": "011001"}},
        {"role": "ADMIN"},  # mass assignment attempt (SEC-05)
        {"date_of_birth": "not-a-date"},
    ],
)
def test_register_validation_errors(client, make_payload, override) -> None:
    """AC-CUS-04, AC-CUS-05."""
    response = client.post("/api/v1/customers", json=make_payload(**override))
    assert response.status_code == 422
    body = response.json()
    assert body["type"] == "validation_error"
    assert body["errors"]
    assert "Str0ng" not in response.text  # submitted input never echoed


def test_me_auth_matrix(client, register, login, settings) -> None:
    """AC-CUS-10."""
    customer = register()
    headers = login(customer["email"])

    ok = client.get("/api/v1/customers/me", headers=headers)
    assert ok.status_code == 200
    assert ok.json()["id"] == customer["id"]

    missing = client.get("/api/v1/customers/me")
    assert missing.status_code == 401
    assert missing.json()["type"] == "not_authenticated"
    assert missing.headers["www-authenticate"] == "Bearer"

    tampered = client.get("/api/v1/customers/me", headers={"Authorization": headers["Authorization"] + "x"})
    assert tampered.status_code == 401
    assert tampered.json()["type"] == "invalid_token"

    expired_token = jwt.encode(
        {
            "sub": customer["id"],
            "role": "CUSTOMER",
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "iat": 1_600_000_000,
            "exp": 1_600_000_100,
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    expired = client.get("/api/v1/customers/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert expired.status_code == 401
    assert expired.json()["type"] == "invalid_token"

    none_alg = jwt.encode({"sub": customer["id"], "role": "ADMIN"}, key="", algorithm="none")
    forged = client.get("/api/v1/customers", headers={"Authorization": f"Bearer {none_alg}"})
    assert forged.status_code == 401


def test_update_profile_publishes_event(client, register, login, bus) -> None:
    """AC-CUS-11."""
    customer = register()
    headers = login(customer["email"])
    response = client.patch("/api/v1/customers/me", json={"phone": "9123456789"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["phone"] == "+919123456789"
    updated = bus.of_type("customer.updated")
    assert len(updated) == 1
    assert updated[0].data == {"customer_id": customer["id"], "changed_fields": ["phone"]}


def test_update_profile_rules(client, register, login, bus) -> None:
    """AC-CUS-12: email immutable, empty body rejected, no-op emits no event."""
    customer = register()
    headers = login(customer["email"])

    email_change = client.patch("/api/v1/customers/me", json={"email": "new@example.com"}, headers=headers)
    assert email_change.status_code == 422
    assert client.get("/api/v1/customers/me", headers=headers).json()["email"] == customer["email"]

    empty = client.patch("/api/v1/customers/me", json={}, headers=headers)
    assert empty.status_code == 422

    noop = client.patch("/api/v1/customers/me", json={"full_name": customer["full_name"]}, headers=headers)
    assert noop.status_code == 200
    assert bus.of_type("customer.updated") == []


def test_change_password(client, register, login) -> None:
    """AC-CUS-13."""
    customer = register()
    headers = login(customer["email"])
    url = "/api/v1/customers/me/password"

    wrong = client.post(
        url, json={"current_password": "Wrong-pass-123", "new_password": "N3wPassword!x"}, headers=headers
    )
    assert wrong.status_code == 400
    assert wrong.json()["type"] == "invalid_current_password"

    reuse = client.post(
        url, json={"current_password": "Str0ngPassw0rd", "new_password": "Str0ngPassw0rd"}, headers=headers
    )
    assert reuse.status_code == 422
    assert reuse.json()["type"] == "password_reuse"

    weak = client.post(url, json={"current_password": "Str0ngPassw0rd", "new_password": "short"}, headers=headers)
    assert weak.status_code == 422

    ok = client.post(url, json={"current_password": "Str0ngPassw0rd", "new_password": "N3wPassword!x"}, headers=headers)
    assert ok.status_code == 204
    assert (
        client.post("/api/v1/auth/token", json={"email": customer["email"], "password": "Str0ngPassw0rd"}).status_code
        == 401
    )
    assert (
        client.post("/api/v1/auth/token", json={"email": customer["email"], "password": "N3wPassword!x"}).status_code
        == 200
    )


def test_get_other_customer_returns_404(client, register, login) -> None:
    """AC-CUS-14: IDOR prevention."""
    a = register(email="a@example.com")
    b = register(email="b@example.com")
    headers = login(a["email"])
    other = client.get(f"/api/v1/customers/{b['id']}", headers=headers)
    assert other.status_code == 404
    assert other.json()["type"] == "customer_not_found"
    assert client.get(f"/api/v1/customers/{a['id']}", headers=headers).status_code == 200


def test_password_not_stored_plaintext(client, register, settings) -> None:
    """AC-CUS-22."""
    register()
    db_path = settings.database_url.split("///", 1)[1]
    with sqlite3.connect(db_path) as conn:
        hashes = [row[0] for row in conn.execute("SELECT password_hash FROM accounts")]
    assert hashes
    assert all(h.startswith("pbkdf2_sha256$") for h in hashes)
    assert not any("Str0ngPassw0rd" in h for h in hashes)


def test_customer_role_cannot_call_staff_endpoints(client, register, login) -> None:
    customer = register()
    headers = login(customer["email"])
    assert client.get("/api/v1/customers", headers=headers).status_code == 403
    assert client.post(f"/api/v1/customers/{customer['id']}/deactivate", headers=headers).status_code == 403


def test_token_lifetime_matches_settings(client, register, settings) -> None:
    customer = register()
    response = client.post("/api/v1/auth/token", json={"email": customer["email"], "password": "Str0ngPassw0rd"})
    assert response.json()["expires_in"] == int(timedelta(minutes=settings.jwt_expires_minutes).total_seconds())
