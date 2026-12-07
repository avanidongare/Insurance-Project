"""Integration tests: access audit (SEC-12, CUS-BR-26, AC-CUS-30) — test-scenario #41."""


def test_reads_are_recorded_and_admin_can_query(client, register, login, admin_headers) -> None:
    customer = register()
    headers = login(customer["email"])
    assert client.get("/api/v1/customers/me", headers=headers).status_code == 200
    assert client.get(f"/api/v1/customers/{customer['id']}", headers=admin_headers).status_code == 200
    assert client.get("/api/v1/customers/does-not-exist", headers=headers).status_code in (403, 404)

    page = client.get("/api/v1/access-log", headers=admin_headers, params={"resource_id": customer["id"]}).json()
    reads = [i for i in page["items"] if i["action"] == "read"]
    assert {(i["actor_role"], i["route"]) for i in reads} >= {
        ("CUSTOMER", "/api/v1/customers/me"),
        ("ADMIN", "/api/v1/customers/{customer_id}"),
    }
    assert all(i["outcome"] == "allowed" and i["resource_type"] == "customer" for i in reads)

    denied = client.get("/api/v1/access-log", headers=admin_headers, params={"actor_id": customer["id"]}).json()
    assert any(i["outcome"] in ("denied", "not_found") for i in denied["items"])


def test_create_records_new_id_and_anonymous_actor(client, register, admin_headers) -> None:
    customer = register()
    page = client.get("/api/v1/access-log", headers=admin_headers, params={"action": "create"}).json()
    entry = next(i for i in page["items"] if i["resource_id"] == customer["id"])
    assert entry["actor_id"] is None and entry["resource_type"] == "customer" and entry["status_code"] == 201


def test_access_log_is_admin_only(client, register, login) -> None:
    customer = register()
    assert client.get("/api/v1/access-log", headers=login(customer["email"])).status_code == 403
    assert client.get("/api/v1/access-log").status_code == 401
