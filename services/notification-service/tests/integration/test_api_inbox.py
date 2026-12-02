"""Integration: customer inbox API (FR-NOT-02)."""

from insurance_shared.security import Role


def _seed(deliver) -> None:  # type: ignore[no-untyped-def]
    """3 in-app notifications + 1 email-only for cust-1, 1 in-app for cust-2."""
    deliver("customer.registered")
    deliver("policy.purchased")
    deliver("claim.submitted")
    deliver("customer.deactivated")  # EMAIL only — never in the inbox
    deliver("policy.purchased", customer_id="cust-2", policy_id="pol-2")


def test_list_inbox(client, deliver, customer) -> None:
    """AC-NOT-11."""
    _seed(deliver)
    response = client.get("/api/v1/notifications", headers=customer)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["total"], body["unread_count"], body["limit"], body["offset"]) == (3, 3, 20, 0)
    assert [n["template"] for n in body["items"]] == ["CLAIM_SUBMITTED", "POLICY_PURCHASED", "CUSTOMER_WELCOME"]
    first = body["items"][0]
    assert first["reference_type"] == "CLAIM" and first["reference_id"] == "clm-1"
    assert first["read"] is False and first["read_at"] is None

    page = client.get("/api/v1/notifications?limit=1&offset=1", headers=customer).json()
    assert [n["template"] for n in page["items"]] == ["POLICY_PURCHASED"] and page["total"] == 3

    client.post(f"/api/v1/notifications/{first['id']}/read", headers=customer)
    unread = client.get("/api/v1/notifications?unread_only=true", headers=customer).json()
    assert unread["total"] == 2 and unread["unread_count"] == 2
    assert first["id"] not in {n["id"] for n in unread["items"]}


def test_inbox_is_isolated_per_customer(client, deliver, token) -> None:
    """AC-NOT-11, SEC-04."""
    _seed(deliver)
    other = client.get("/api/v1/notifications", headers=token(Role.CUSTOMER, "cust-2")).json()
    assert [n["reference_id"] for n in other["items"]] == ["pol-2"]
    nobody = client.get("/api/v1/notifications", headers=token(Role.CUSTOMER, "cust-9")).json()
    assert nobody == {"items": [], "total": 0, "limit": 20, "offset": 0, "unread_count": 0}


def test_inbox_requires_customer(client, deliver, token) -> None:
    """AC-NOT-12, NOT-BR-11."""
    deliver("policy.purchased")
    for role in (Role.ADJUSTER, Role.ADMIN, Role.SYSTEM):
        headers = token(role, "staff-1")
        assert client.get("/api/v1/notifications", headers=headers).status_code == 403
        assert client.post("/api/v1/notifications/any/read", headers=headers).status_code == 403
    response = client.get("/api/v1/notifications")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


def test_mark_read(client, deliver, customer, token, clock) -> None:
    """AC-NOT-13, NOT-BR-12."""
    _seed(deliver)
    items = client.get("/api/v1/notifications", headers=customer).json()["items"]
    target = items[1]["id"]

    first = client.post(f"/api/v1/notifications/{target}/read", headers=customer)
    assert first.status_code == 200, first.text
    assert first.json()["read"] is True and first.json()["read_at"] is not None
    clock.tick(60)
    again = client.post(f"/api/v1/notifications/{target}/read", headers=customer)
    assert again.status_code == 200 and again.json()["read_at"] == first.json()["read_at"]
    assert client.get("/api/v1/notifications", headers=customer).json()["unread_count"] == 2

    other_customer = token(Role.CUSTOMER, "cust-2")
    response = client.post(f"/api/v1/notifications/{target}/read", headers=other_customer)
    assert response.status_code == 404 and response.json()["type"].endswith("notification_not_found")
    assert client.post("/api/v1/notifications/does-not-exist/read", headers=customer).status_code == 404


def test_email_only_notification_is_not_in_inbox(client, deliver, customer, db) -> None:
    """AC-NOT-13: an email-only notification cannot be marked read through the inbox."""
    deliver("customer.deactivated")
    (notification_id,) = db("SELECT id FROM notifications")[0]
    assert client.post(f"/api/v1/notifications/{notification_id}/read", headers=customer).status_code == 404


def test_probes(client) -> None:
    """AC-NOT-16."""
    assert client.get("/health").json() == {"status": "ok", "service": "notification-service"}
    assert client.get("/ready").json() == {"status": "ready", "service": "notification-service"}
