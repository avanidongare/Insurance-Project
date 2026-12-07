"""SureClaim web front end: serves the single-page app and proxies its API calls to the six services.

    python scripts/run_local.py      # terminal 1: the platform (ports 8001-8006)
    python web/server.py             # terminal 2: the UI on http://127.0.0.1:3000

The browser only talks to this origin. ``/svc/<service>/api/v1/...`` is forwarded to that service, with the
caller's bearer token passed through unchanged; each service still does its own authentication and authorisation.
Only public ``/api/v1/`` paths are forwarded: ``/internal/*`` endpoints are never reachable from the browser.
Local development front end. In production this sits behind the API gateway (docs/architecture.md).

In containers each service has its own host: ``<SERVICE>_SERVICE_URL`` (e.g. ``POLICY_SERVICE_URL=http://policy-service:8002``)
overrides ``http://$SERVICES_HOST:<port>`` per service; ``WEB_HOST`` / ``WEB_PORT`` set the listen address.
"""

import os
import re
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
HOST = os.environ.get("SERVICES_HOST", "127.0.0.1")
SERVICES = {
    "customer": ("Customer", 8001),
    "policy": ("Policy", 8002),
    "claim": ("Claims", 8003),
    "document": ("Documents", 8004),
    "fraud": ("Fraud", 8005),
    "notification": ("Notifications", 8006),
}
_SAFE_PATH = re.compile(r"^api/v1/[A-Za-z0-9/_.-]*$")
_FORWARD_REQUEST = ("authorization", "content-type", "accept", "x-correlation-id")
_FORWARD_RESPONSE = (
    "content-type",
    "content-disposition",
    "x-correlation-id",
    "location",
    "www-authenticate",
    "retry-after",
)
MAX_BODY = 11 * 1024 * 1024  # document-service accepts 10 MB files; leave room for multipart framing
# SEC-15 for the browser-facing page: scripts only from this origin, no framing, no plugins, API calls same-origin.
# Inline style attributes are used by the views, hence 'unsafe-inline' for styles only.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def service_base(service: str) -> str:
    """Base URL of a service: ``<SERVICE>_SERVICE_URL`` if set (containers), else ``http://$SERVICES_HOST:<port>``."""
    override = os.environ.get(f"{service.upper()}_SERVICE_URL")
    return override.rstrip("/") if override else f"http://{HOST}:{SERVICES[service][1]}"


def target_url(service: str, path: str) -> str | None:
    """Upstream URL for a proxied call, or None when the service or path is not allowed."""
    if service not in SERVICES or not _SAFE_PATH.match(path) or ".." in path:
        return None
    return f"{service_base(service)}/{path}"


def _problem(status: int, error_type: str, detail: str) -> JSONResponse:
    body = {"type": error_type, "title": error_type.replace("_", " ").capitalize(), "status": status, "detail": detail}
    return JSONResponse(body, status_code=status, media_type="application/problem+json")


def create_app(transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    app = FastAPI(title="SureClaim web", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    def client(timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout, transport=transport)

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(ROOT / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": "web"}

    @app.get("/api/status")
    async def status() -> list[dict]:
        results = []
        async with client(2.0) as http:
            for key, (name, port) in SERVICES.items():
                try:
                    response = await http.get(f"{service_base(key)}/health")
                    state = "online" if response.status_code == 200 else "degraded"
                except httpx.HTTPError:
                    state = "offline"
                results.append({"key": key, "name": name, "port": port, "status": state})
        return results

    @app.api_route("/svc/{service}/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"])
    async def proxy(service: str, path: str, request: Request) -> Response:
        url = target_url(service, path)
        if url is None:
            return _problem(404, "not_found", "Unknown service or path.")
        body = await request.body()
        if len(body) > MAX_BODY:
            return _problem(413, "file_too_large", "Request body is too large.")
        headers = {k: v for k, v in request.headers.items() if k.lower() in _FORWARD_REQUEST}
        try:
            async with client(20.0) as http:
                upstream = await http.request(
                    request.method, url, params=request.query_params, content=body, headers=headers
                )
        except httpx.HTTPError:
            name = SERVICES[service][0]
            return _problem(503, "service_unavailable", f"{name} service is not reachable. Is the platform running?")
        out = {k: v for k, v in upstream.headers.items() if k.lower() in _FORWARD_RESPONSE}
        return Response(upstream.content, status_code=upstream.status_code, headers=out)

    return app


app = create_app()

if __name__ == "__main__":
    host = os.environ.get("WEB_HOST", "127.0.0.1")  # 0.0.0.0 inside the container
    uvicorn.run(app, host=host, port=int(os.environ.get("WEB_PORT", "3000")), server_header=False)
