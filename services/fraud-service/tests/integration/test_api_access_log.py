"""Access audit (SEC-12, FRD-BR-14, AC-FRD-16)."""

from insurance_shared.security import Role


def test_fraud_reads_are_audited_and_log_is_admin_only(client, token, adjuster, customer) -> None:
    admin = token(Role.ADMIN, "admin-1")
    assert client.get("/api/v1/fraud/assessments", headers=adjuster).status_code == 200
    page = client.get("/api/v1/access-log", headers=admin, params={"actor_id": "adj-1"}).json()
    assert [(r["action"], r["route"], r["outcome"]) for r in page["items"]] == [
        ("read", "/api/v1/fraud/assessments", "allowed")
    ]
    assert client.get("/api/v1/access-log", headers=customer).status_code == 403
