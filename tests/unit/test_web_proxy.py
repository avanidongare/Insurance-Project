"""web/server.py: the browser-facing proxy forwards only public /api/v1 paths of known services."""

import importlib.util
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

SERVER = Path(__file__).resolve().parents[2] / "web" / "server.py"


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("sureclaim_web_server", SERVER)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


web = _load()


@pytest.mark.parametrize(
    ("service", "path", "allowed"),
    [
        ("claim", "api/v1/claims", True),
        ("notification", "api/v1/notifications/abc-123/read", True),
        ("policy", "internal/policies/abc", False),  # SYSTEM-only endpoints never reachable from the browser
        ("policy", "internal/jobs/expire-policies", False),
        ("claim", "api/v1/../../internal/x", False),
        ("claim", "docs", False),
        ("billing", "api/v1/anything", False),
    ],
)
def test_target_url_allowlist(service: str, path: str, allowed: bool) -> None:
    assert (web.target_url(service, path) is not None) is allowed


def test_proxy_forwards_auth_and_body() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(url=str(request.url), auth=request.headers.get("authorization"), body=request.content)
        return httpx.Response(201, json={"ok": True}, headers={"Location": "/api/v1/claims/1", "X-Secret": "nope"})

    client = TestClient(web.create_app(httpx.MockTransport(handler)))
    response = client.post(
        "/svc/claim/api/v1/claims?x=1", json={"a": 1}, headers={"Authorization": "Bearer t0k", "Cookie": "c=1"}
    )
    assert response.status_code == 201 and response.json() == {"ok": True}
    assert seen["url"] == "http://127.0.0.1:8003/api/v1/claims?x=1"
    assert seen["auth"] == "Bearer t0k" and seen["body"] == b'{"a":1}'
    assert response.headers["location"] == "/api/v1/claims/1"
    assert "x-secret" not in response.headers


def test_proxy_blocks_internal_and_reports_down_services() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = TestClient(web.create_app(httpx.MockTransport(down)))
    assert client.get("/svc/policy/internal/policies/1").status_code == 404
    response = client.get("/svc/fraud/api/v1/fraud/assessments")
    assert response.status_code == 503
    assert response.json()["type"] == "service_unavailable"
    assert client.get("/").status_code == 200
    assert client.get("/static/views.js").status_code == 200


def test_page_and_proxy_carry_security_headers_and_retry_after() -> None:
    """SEC-15: the browser page gets a strict CSP; a service's 429 Retry-After reaches the browser."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"type": "rate_limited", "detail": "Too many requests. Please wait 7 seconds and try again."},
            headers={"Retry-After": "7", "Server": "uvicorn"},
        )

    client = TestClient(web.create_app(httpx.MockTransport(handler)))
    page = client.get("/")
    csp = page.headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    assert page.headers["x-frame-options"] == "DENY"
    assert page.headers["x-content-type-options"] == "nosniff"
    limited = client.get("/svc/claim/api/v1/claims")
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "7"
    assert limited.headers["referrer-policy"] == "no-referrer"


def test_service_url_override_for_containers(monkeypatch) -> None:
    """In docker compose each service has its own host (POLICY_SERVICE_URL=http://policy-service:8002)."""
    monkeypatch.setenv("POLICY_SERVICE_URL", "http://policy-service:8002/")
    assert web.target_url("policy", "api/v1/assistant/chat") == "http://policy-service:8002/api/v1/assistant/chat"
    assert web.target_url("claim", "api/v1/claims").endswith(":8003/api/v1/claims")
    assert web.target_url("policy", "internal/policies/x") is None
