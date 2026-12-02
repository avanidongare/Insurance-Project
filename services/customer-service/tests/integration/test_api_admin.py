"""Integration tests: admin & adjuster capabilities (AC-CUS-09, 15..19)."""

from fastapi.testclient import TestClient

from customer_service.main import create_app

STAFF_PASSWORD = "Adjust3r-Pass"


def _create_staff(client, admin_headers, role: str, email: str) -> dict:
    response = client.post(
        "/api/v1/staff",
        json={"display_name": "Ravi Kumar", "email": email, "password": STAFF_PASSWORD, "role": role},
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_staff(client, admin_headers, register, login) -> None:
    """AC-CUS-18."""
    adjuster = _create_staff(client, admin_headers, "ADJUSTER", "ravi@insurer.example.com")
    assert adjuster["role"] == "ADJUSTER"
    token = client.post("/api/v1/auth/token", json={"email": "ravi@insurer.example.com", "password": STAFF_PASSWORD})
    assert token.json()["role"] == "ADJUSTER"

    duplicate = client.post(
        "/api/v1/staff",
        json={
            "display_name": "Ravi Two",
            "email": "RAVI@insurer.example.com",
            "password": STAFF_PASSWORD,
            "role": "ADMIN",
        },
        headers=admin_headers,
    )
    assert duplicate.status_code == 409

    customer = register()
    forbidden = client.post(
        "/api/v1/staff",
        json={"display_name": "Evil Doer", "email": "evil@x.com", "password": STAFF_PASSWORD, "role": "ADMIN"},
        headers=login(customer["email"]),
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["type"] == "forbidden"


def test_adjuster_permissions(client, admin_headers, register, login) -> None:
    """AC-CUS-15."""
    customer = register()
    _create_staff(client, admin_headers, "ADJUSTER", "adj@insurer.example.com")
    adj = login("adj@insurer.example.com", STAFF_PASSWORD)
    assert client.get(f"/api/v1/customers/{customer['id']}", headers=adj).status_code == 200
    assert client.get("/api/v1/customers", headers=adj).status_code == 403
    assert client.get("/api/v1/customers/me", headers=adj).status_code == 403  # staff have no profile


def test_admin_list_pagination(client, admin_headers, register) -> None:
    """AC-CUS-16."""
    ids = [register(email=f"user{i}@example.com")["id"] for i in range(3)]
    page = client.get("/api/v1/customers?limit=2&offset=0", headers=admin_headers)
    assert page.status_code == 200
    body = page.json()
    assert body["total"] == 3
    assert len(body["items"]) == 2
    assert {i["id"] for i in body["items"]} <= set(ids)

    second = client.get("/api/v1/customers?limit=2&offset=2", headers=admin_headers).json()
    assert len(second["items"]) == 1

    client.post(f"/api/v1/customers/{ids[0]}/deactivate", headers=admin_headers)
    deactivated = client.get("/api/v1/customers?status=DEACTIVATED", headers=admin_headers).json()
    assert [c["id"] for c in deactivated["items"]] == [ids[0]]

    assert client.get("/api/v1/customers?limit=101", headers=admin_headers).status_code == 422
    assert client.get("/api/v1/customers?status=BOGUS", headers=admin_headers).status_code == 422


def test_deactivate_flow(client, admin_headers, register, login, bus) -> None:
    """AC-CUS-09, AC-CUS-17."""
    customer = register()
    customer_headers = login(customer["email"])

    response = client.post(f"/api/v1/customers/{customer['id']}/deactivate", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["status"] == "DEACTIVATED"
    assert bus.of_type("customer.deactivated")[0].data == {"customer_id": customer["id"]}

    login_attempt = client.post("/api/v1/auth/token", json={"email": customer["email"], "password": "Str0ngPassw0rd"})
    assert login_attempt.status_code == 403
    assert login_attempt.json()["type"] == "account_deactivated"

    me = client.get("/api/v1/customers/me", headers=customer_headers)  # previously issued token
    assert me.status_code == 403
    assert me.json()["type"] == "account_deactivated"

    again = client.post(f"/api/v1/customers/{customer['id']}/deactivate", headers=admin_headers)
    assert again.status_code == 409
    assert again.json()["type"] == "account_already_deactivated"

    missing = client.post("/api/v1/customers/00000000-0000-0000-0000-000000000000/deactivate", headers=admin_headers)
    assert missing.status_code == 404


def test_bootstrap_admin_idempotent(settings, clock) -> None:
    """AC-CUS-19: two startups against the same DB create exactly one admin."""
    for _ in range(2):
        with TestClient(create_app(settings, clock=clock)) as c:
            token = c.post(
                "/api/v1/auth/token",
                json={
                    "email": settings.bootstrap_admin_email,
                    "password": settings.bootstrap_admin_password.get_secret_value(),
                },
            )
            assert token.status_code == 200
            assert token.json()["role"] == "ADMIN"
    import sqlite3

    with sqlite3.connect(settings.database_url.split("///", 1)[1]) as conn:
        (count,) = conn.execute("SELECT COUNT(*) FROM accounts WHERE role='ADMIN'").fetchone()
    assert count == 1
