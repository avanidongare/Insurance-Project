"""Integration tests: login, JWT claims, uniform failures, lockout (AC-CUS-06..08)."""

import jwt


def test_login_success_claims(client, register, settings) -> None:
    """AC-CUS-06."""
    customer = register()
    response = client.post(
        "/api/v1/auth/token", json={"email": customer["email"].upper(), "password": "Str0ngPassw0rd"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["role"] == "CUSTOMER"
    assert body["account_id"] == customer["id"]
    claims = jwt.decode(
        body["access_token"],
        settings.jwt_secret,
        algorithms=["HS256"],
        audience=settings.jwt_audience,
        issuer=settings.jwt_issuer,
    )
    assert claims["sub"] == customer["id"]
    assert claims["role"] == "CUSTOMER"
    assert {"iat", "exp", "jti"} <= claims.keys()
    assert claims["exp"] - claims["iat"] == settings.jwt_expires_minutes * 60


def test_login_uniform_failure(client, register) -> None:
    """AC-CUS-07 / CUS-BR-09."""
    customer = register()
    unknown = client.post("/api/v1/auth/token", json={"email": "ghost@example.com", "password": "Whatever-123"})
    wrong = client.post("/api/v1/auth/token", json={"email": customer["email"], "password": "Wrong-pass-123"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["type"] == wrong.json()["type"] == "invalid_credentials"
    assert unknown.json()["detail"] == wrong.json()["detail"]


def test_login_lockout_and_unlock(client, register, clock) -> None:
    """AC-CUS-08 / CUS-BR-08."""
    customer = register()
    creds_bad = {"email": customer["email"], "password": "Wrong-pass-123"}
    creds_good = {"email": customer["email"], "password": "Str0ngPassw0rd"}
    for _ in range(5):
        assert client.post("/api/v1/auth/token", json=creds_bad).status_code == 401

    locked = client.post("/api/v1/auth/token", json=creds_good)
    assert locked.status_code == 401
    assert locked.json()["type"] == "invalid_credentials"

    clock.advance(minutes=15)
    assert client.post("/api/v1/auth/token", json=creds_good).status_code == 200
    # counter was reset: four more failures do not lock
    for _ in range(4):
        client.post("/api/v1/auth/token", json=creds_bad)
    assert client.post("/api/v1/auth/token", json=creds_good).status_code == 200


def test_login_validation_error(client) -> None:
    response = client.post("/api/v1/auth/token", json={"email": "a@b.c"})
    assert response.status_code == 422
    assert response.json()["type"] == "validation_error"
