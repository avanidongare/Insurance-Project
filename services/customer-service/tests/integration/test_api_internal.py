"""Integration tests: internal customer lookup for claim-service (AC-CUS-23, CUS-BR-20)."""

from insurance_shared.security.principal import Role


def _system_headers(client) -> dict[str, str]:  # type: ignore[no-untyped-def]
    token = client.app.state.token_service.issue("claim-service", Role.SYSTEM).access_token
    return {"Authorization": f"Bearer {token}"}


def test_internal_lookup_returns_status_and_tenure_only(client, register) -> None:
    customer = register()
    response = client.get(f"/internal/customers/{customer['id']}", headers=_system_headers(client))
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"customer_id", "status", "customer_since", "kyc_status"}  # no name, contact, address or DOB
    assert body["kyc_status"] == "NOT_STARTED"
    assert body["customer_id"] == customer["id"]
    assert body["status"] == "ACTIVE"
    assert body["customer_since"] == customer["created_at"][:10]


def test_internal_lookup_reflects_deactivation(client, register, admin_headers) -> None:
    customer = register()
    assert client.post(f"/api/v1/customers/{customer['id']}/deactivate", headers=admin_headers).status_code == 200
    body = client.get(f"/internal/customers/{customer['id']}", headers=_system_headers(client)).json()
    assert body["status"] == "DEACTIVATED"


def test_internal_lookup_is_system_only(client, register, login, admin_headers) -> None:
    customer = register()
    own = login(customer["email"])
    for headers in (own, admin_headers):
        assert client.get(f"/internal/customers/{customer['id']}", headers=headers).status_code == 403
    assert client.get(f"/internal/customers/{customer['id']}").status_code == 401


def test_internal_lookup_unknown_customer(client) -> None:
    response = client.get("/internal/customers/does-not-exist", headers=_system_headers(client))
    assert response.status_code == 404
    assert response.json()["type"] == "customer_not_found"
