"""API contract tests: fraud-service OpenAPI must match services/fraud-service/specs/api-spec.md."""

import re
from pathlib import Path

import pytest

SPEC = Path(__file__).resolve().parents[2] / "services" / "fraud-service" / "specs" / "api-spec.md"
_ENDPOINT_RE = re.compile(r"^## \d+\..*?`(GET|POST|PATCH|PUT|DELETE) (/[^`?\s]+)")
_PROBE_RE = re.compile(r"`(GET) (/health|/ready)`")


def _spec_endpoints() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for line in SPEC.read_text(encoding="utf-8").splitlines():
        if match := _ENDPOINT_RE.match(line):
            found.add((match.group(1), match.group(2)))
        found.update(_PROBE_RE.findall(line))
    return found


@pytest.fixture
def openapi(fraud_client) -> dict:
    return fraud_client.get("/openapi.json").json()


def test_no_missing_or_undocumented_endpoints(openapi) -> None:
    spec = _spec_endpoints()
    impl = {(m.upper(), p) for p, ops in openapi["paths"].items() for m in ops}
    assert len(spec) >= 5
    assert spec - impl == set(), f"specified but not implemented: {spec - impl}"
    assert impl - spec == set(), f"implemented but not specified: {impl - spec}"


@pytest.mark.parametrize(
    ("method", "path", "codes"),
    [
        ("get", "/api/v1/fraud/assessments", {"200", "403", "422"}),
        ("get", "/api/v1/fraud/assessments/{claim_id}", {"200", "403", "404"}),
        ("post", "/api/v1/fraud/assessments/{claim_id}/review", {"200", "403", "404", "409", "422"}),
    ],
)
def test_documented_status_codes(openapi, method: str, path: str, codes: set[str]) -> None:
    documented = set(openapi["paths"][path][method]["responses"])
    assert codes <= documented, f"{method.upper()} {path} missing {codes - documented}"


def test_every_api_endpoint_requires_bearer(openapi) -> None:
    for path, ops in openapi["paths"].items():
        if path.startswith("/api/"):
            assert all(op.get("security") for op in ops.values()), path


def test_errors_are_problem_json(fraud_client) -> None:
    response = fraud_client.get("/api/v1/fraud/assessments")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["correlation_id"] == response.headers["X-Correlation-ID"]
