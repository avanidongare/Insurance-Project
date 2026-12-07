"""API contract tests: policy-service OpenAPI must match services/policy-service/specs/api-spec.md (AR-09, AR-10)."""

import re
from pathlib import Path

import pytest

SPEC = Path(__file__).resolve().parents[2] / "services" / "policy-service" / "specs" / "api-spec.md"
_ENDPOINT_RE = re.compile(r"^## \d+\..*?`(GET|POST|PATCH|PUT|DELETE) (/[^`?\s]+)")
_PROBE_RE = re.compile(r"`(GET) (/health|/ready)`")
PUBLIC = {("get", "/health"), ("get", "/ready")}


def _spec_endpoints() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for line in SPEC.read_text(encoding="utf-8").splitlines():
        if match := _ENDPOINT_RE.match(line):
            found.add((match.group(1), match.group(2)))
        found.update(_PROBE_RE.findall(line))
    return found


@pytest.fixture
def openapi(policy_client) -> dict:
    return policy_client.get("/openapi.json").json()


def test_no_missing_or_undocumented_endpoints(openapi) -> None:
    spec = _spec_endpoints()
    impl = {(m.upper(), p) for p, ops in openapi["paths"].items() for m in ops}
    assert len(spec) >= 11
    assert spec - impl == set(), f"specified but not implemented: {spec - impl}"
    assert impl - spec == set(), f"implemented but not specified: {impl - spec}"


@pytest.mark.parametrize(
    ("method", "path", "codes"),
    [
        ("post", "/api/v1/quotes", {"201", "403", "422"}),
        ("post", "/api/v1/policies", {"201", "403", "404", "409", "422"}),
        ("get", "/api/v1/policies", {"200", "422"}),
        ("get", "/api/v1/policies/{policy_id}", {"200", "404"}),
        ("get", "/api/v1/policies/{policy_id}/history", {"200", "404"}),
        ("post", "/api/v1/policies/{policy_id}/renew", {"200", "403", "404", "409", "422"}),
        ("post", "/api/v1/policies/{policy_id}/cancel", {"200", "404", "409", "422"}),
        ("post", "/api/v1/assistant/chat", {"200", "403", "404", "422", "503"}),
        ("get", "/internal/policies/{policy_id}", {"200", "403", "404"}),
        ("post", "/internal/jobs/expire-policies", {"200", "403"}),
    ],
)
def test_documented_status_codes(openapi, method: str, path: str, codes: set[str]) -> None:
    documented = set(openapi["paths"][path][method]["responses"])
    assert codes <= documented, f"{method.upper()} {path} missing {codes - documented}"


def test_all_non_probe_endpoints_require_bearer(openapi) -> None:
    for path, ops in openapi["paths"].items():
        for method, op in ops.items():
            if (method, path) not in PUBLIC:
                assert op.get("security"), f"{method.upper()} {path} has no security requirement"


def test_money_fields_are_strings(openapi) -> None:
    """skill.md §5: money is a 2-decimal string, never a float."""
    premium = openapi["components"]["schemas"]["PremiumOut"]["properties"]
    for field in ("tp_premium", "od_premium", "net_premium", "gst", "total_premium"):
        assert premium[field]["type"] == "string", field


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [("get", "/api/v1/policies", 401), ("post", "/api/v1/quotes", 401), ("get", "/nope", 404)],
)
def test_errors_are_problem_json(policy_client, method, path, status) -> None:
    response = policy_client.request(method.upper(), path, json={})
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["correlation_id"] == response.headers["X-Correlation-ID"]
