"""Access audit (SEC-12, DOC-BR-19, AC-DOC-21)."""

from insurance_shared.security import Role


def test_document_reads_are_audited_and_log_is_admin_only(client, token, customer) -> None:
    admin = token(Role.ADMIN, "admin-1")
    client.get("/api/v1/documents/doc-404", headers=customer)
    page = client.get("/api/v1/access-log", headers=admin, params={"resource_id": "doc-404"}).json()
    [row] = page["items"]
    assert (row["action"], row["actor_id"], row["resource_type"], row["outcome"]) == (
        "read",
        "cust-1",
        "document",
        "denied",  # 404 = IDOR-style denial (SEC-12)
    )
    assert client.get("/api/v1/access-log", headers=customer).status_code == 403
