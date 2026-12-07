"""SEC-15 HTTP security guardrails (insurance_shared.http_guard)."""

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel

from insurance_shared.audit import outcome_for
from insurance_shared.config import BaseServiceSettings
from insurance_shared.fastapi_errors import install_exception_handlers
from insurance_shared.http_guard import GuardPolicy, RouteRule, SecurityGuardMiddleware, SlidingWindowLimiter
from insurance_shared.middleware import CorrelationIdMiddleware
from insurance_shared.security import TokenService, TokenSettings
from insurance_shared.security.principal import Role

SECRET = "unit-test-secret-0123456789-0123456789"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Item(BaseModel):
    name: str


def _app(clock: Clock, **policy: object) -> tuple[FastAPI, TokenService]:
    app = FastAPI()
    tokens = TokenService(TokenSettings(SECRET, "iss", "aud"))
    app.state.token_service = tokens
    rules = (
        RouteRule("POST", "/api/v1/auth/token", bucket="auth"),
        RouteRule("POST", r"/api/v1/things/[^/]+/ai", bucket="ai"),
        RouteRule("POST", "/api/v1/upload", max_bytes=4096, multipart=True),
    )
    values: dict = {"per_minute": 5, "auth_per_minute": 2, "ai_per_minute": 3, "max_request_bytes": 2048}
    values.update(policy)
    app.add_middleware(SecurityGuardMiddleware, policy=GuardPolicy(rules=rules, clock=clock, **values))
    app.add_middleware(CorrelationIdMiddleware)
    install_exception_handlers(app)

    @app.get("/api/v1/things")
    def things() -> dict:
        return {"ok": True}

    @app.post("/api/v1/things")
    def create(item: Item) -> dict:
        return {"name": item.name}

    @app.post("/api/v1/auth/token")
    def login() -> dict:
        return {"ok": True}

    @app.post("/api/v1/things/{thing_id}/ai")
    def ai(thing_id: str) -> dict:
        return {"id": thing_id}

    @app.post("/api/v1/upload")
    async def upload(request: Request) -> dict:
        return {"size": len(await request.body())}

    @app.get("/internal/things")
    def internal() -> dict:
        return {"ok": True}

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    return app, tokens


def _token(tokens: TokenService, subject: str, role: Role = Role.CUSTOMER) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens.issue(subject, role).access_token}"}


@pytest.fixture
def clock() -> Clock:
    return Clock()


def test_security_headers_on_api_and_other_responses(clock: Clock) -> None:
    app, _ = _app(clock)
    client = TestClient(app)
    api = client.get("/api/v1/things")
    for name, value in {
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "no-referrer",
        "cross-origin-opener-policy": "same-origin",
        "cross-origin-resource-policy": "same-origin",
        "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
        "cache-control": "no-store",
    }.items():
        assert api.headers[name] == value
    assert "strict-transport-security" not in api.headers
    health = client.get("/health")
    assert health.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" not in health.headers  # Swagger /docs keeps working


def test_hsts_only_when_enabled(clock: Clock) -> None:
    app, _ = _app(clock, hsts=True)
    assert TestClient(app).get("/health").headers["strict-transport-security"].startswith("max-age=31536000")


def test_body_over_limit_is_413_before_the_endpoint(clock: Clock) -> None:
    app, _ = _app(clock)
    r = TestClient(app).post("/api/v1/things", json={"name": "x" * 4000})
    assert r.status_code == 413
    assert r.headers["content-type"] == "application/problem+json"
    body = r.json()
    assert body["type"] == "payload_too_large"
    assert body["correlation_id"] == r.headers["x-correlation-id"]


def test_streamed_body_over_limit_is_413(clock: Clock) -> None:
    app, _ = _app(clock)

    def chunks():  # no Content-Length: the guard counts while the body streams in
        for _ in range(10):
            yield b"x" * 1024

    r = TestClient(app).post("/api/v1/upload", content=chunks(), headers={"Content-Type": "multipart/form-data"})
    assert r.status_code == 413
    assert r.json()["type"] == "payload_too_large"


def test_route_can_allow_a_larger_multipart_body(clock: Clock) -> None:
    app, _ = _app(clock)
    client = TestClient(app)
    ok = client.post("/api/v1/upload", content=b"x" * 3000, headers={"Content-Type": "multipart/form-data; b=1"})
    assert ok.status_code == 200
    assert ok.json() == {"size": 3000}


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", ""])
def test_wrong_media_type_is_415(clock: Clock, content_type: str) -> None:
    app, _ = _app(clock)
    r = TestClient(app).post("/api/v1/things", content=b'{"name": "a"}', headers={"Content-Type": content_type})
    assert r.status_code == 415
    assert r.json()["type"] == "unsupported_media_type"


def test_json_and_empty_bodies_pass_the_media_type_check(clock: Clock) -> None:
    app, _ = _app(clock)
    client = TestClient(app)
    assert client.post("/api/v1/things", json={"name": "a"}).status_code == 200
    assert client.post("/api/v1/auth/token").status_code == 200  # no body, no Content-Type needed


def test_default_limit_per_caller_with_retry_after(clock: Clock) -> None:
    app, tokens = _app(clock)
    client = TestClient(app)
    alice, bob = _token(tokens, "alice"), _token(tokens, "bob")
    assert all(client.get("/api/v1/things", headers=alice).status_code == 200 for _ in range(5))
    blocked = client.get("/api/v1/things", headers=alice)
    assert blocked.status_code == 429
    assert blocked.json()["type"] == "rate_limited"
    assert 1 <= int(blocked.headers["retry-after"]) <= 60
    assert blocked.headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/v1/things", headers=bob).status_code == 200  # other callers are unaffected
    clock.now += 61
    assert client.get("/api/v1/things", headers=alice).status_code == 200  # the window slides


def test_auth_routes_limited_per_ip(clock: Clock) -> None:
    app, _ = _app(clock)
    client = TestClient(app)
    assert [client.post("/api/v1/auth/token").status_code for _ in range(3)] == [200, 200, 429]


def test_ai_routes_have_their_own_stricter_bucket(clock: Clock) -> None:
    app, tokens = _app(clock)
    client = TestClient(app)
    alice = _token(tokens, "alice")
    codes = [client.post("/api/v1/things/t1/ai", headers=alice).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert client.get("/api/v1/things", headers=alice).status_code == 200  # default bucket still has room


def test_system_tokens_internal_and_health_are_exempt(clock: Clock) -> None:
    app, tokens = _app(clock)
    client = TestClient(app)
    system = _token(tokens, "claim-service", Role.SYSTEM)
    assert all(client.get("/api/v1/things", headers=system).status_code == 200 for _ in range(10))
    assert all(client.get("/internal/things").status_code == 200 for _ in range(10))
    assert all(client.get("/health").status_code == 200 for _ in range(10))


def test_invalid_token_is_limited_by_ip(clock: Clock) -> None:
    app, _ = _app(clock)
    client = TestClient(app)
    forged = {"Authorization": "Bearer not-a-token"}
    codes = [client.get("/api/v1/things", headers=forged).status_code for _ in range(6)]
    assert codes[-1] == 429
    assert client.get("/api/v1/things").status_code == 429  # same IP bucket as the anonymous caller


def test_x_forwarded_for_is_not_trusted(clock: Clock) -> None:
    app, _ = _app(clock)
    client = TestClient(app)
    codes = [
        client.post("/api/v1/auth/token", headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code for i in range(3)
    ]
    assert codes[-1] == 429


def test_disabled_rate_limit(clock: Clock) -> None:
    app, _ = _app(clock, rate_limit_enabled=False)
    client = TestClient(app)
    assert all(client.post("/api/v1/auth/token").status_code == 200 for _ in range(10))


def test_limiter_memory_is_bounded(clock: Clock) -> None:
    limiter = SlidingWindowLimiter(clock, max_keys=3)
    for key in "abcde":
        assert limiter.hit("default", key, 1) is None
    assert limiter.hit("default", "a", 1) is None  # "a" was evicted, so it starts again


def test_policy_from_settings_and_production_guard() -> None:
    settings = BaseServiceSettings(env="staging", rate_limit_per_minute=7, ai_rate_limit_per_minute=2)
    policy = GuardPolicy.from_settings(settings, [RouteRule("POST", "/x", bucket="ai")])
    assert (policy.per_minute, policy.ai_per_minute, policy.auth_per_minute) == (7, 2, 20)
    assert policy.hsts is True
    assert policy.max_request_bytes == 1_048_576
    with pytest.raises(ValueError, match="RATE_LIMIT_ENABLED"):
        BaseServiceSettings(env="production", jwt_secret="x" * 40, rate_limit_enabled=False)


def test_rate_limited_requests_are_audited_as_denied() -> None:
    assert outcome_for(429) == "denied"
    assert outcome_for(413) == "error"
