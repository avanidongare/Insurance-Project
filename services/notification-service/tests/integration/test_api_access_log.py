"""Access audit (SEC-12, NOT-BR-14, AC-NOT-17)."""

from insurance_shared.security import Role


def test_notification_reads_are_audited_and_log_is_admin_only(client, token, customer) -> None:
    admin = token(Role.ADMIN, "admin-1")
    assert client.get("/api/v1/notifications", headers=customer).status_code == 200
    page = client.get("/api/v1/access-log", headers=admin, params={"action": "read"}).json()
    assert any(r["route"] == "/api/v1/notifications" and r["actor_role"] == "CUSTOMER" for r in page["items"])
    assert client.get("/api/v1/access-log", headers=customer).status_code == 403
