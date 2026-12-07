"""Integration tests: HTTP security guardrails (SEC-15, NOT-BR-15, AC-NOT-18)."""


def test_notifications_carry_security_headers(client, customer) -> None:
    response = client.get("/api/v1/notifications", headers=customer)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
