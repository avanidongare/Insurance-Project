"""Integration tests: HTTP security guardrails (SEC-15, CUS-BR-27, AC-CUS-31)."""

SEC_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
}


def test_login_is_rate_limited_per_ip_and_audited(client) -> None:
    creds = {"email": "nobody@example.com", "password": "Wr0ngPassw0rd"}
    codes = [client.post("/api/v1/auth/token", json=creds).status_code for _ in range(20)]
    assert codes == [401] * 20
    blocked = client.post("/api/v1/auth/token", json=creds)
    assert blocked.status_code == 429
    assert blocked.json()["type"] == "rate_limited"
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["content-type"] == "application/problem+json"

    entries, _ = client.app.state.access_auditor.query(limit=50)
    limited = [e for e in entries if e.status_code == 429]
    assert len(limited) == 1
    assert limited[0].outcome == "denied"
    assert limited[0].route == "/api/v1/auth/token"


def test_wrong_media_type_and_oversized_body(client, make_payload) -> None:
    text = client.post("/api/v1/customers", content=b"full_name=x", headers={"Content-Type": "text/plain"})
    assert text.status_code == 415
    assert text.json()["type"] == "unsupported_media_type"
    big = make_payload()
    big["full_name"] = "x" * (2 * 1024 * 1024)
    huge = client.post("/api/v1/customers", json=big)
    assert huge.status_code == 413
    assert huge.json()["type"] == "payload_too_large"


def test_every_api_response_carries_security_headers(client, register, login) -> None:
    customer = register()
    response = client.get("/api/v1/customers/me", headers=login(customer["email"]))
    assert response.status_code == 200
    for name, value in SEC_HEADERS.items():
        assert response.headers[name] == value
    assert "server" not in response.headers
