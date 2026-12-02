"""API contract tests: claim-service OpenAPI must match services/claim-service/specs/api-spec.md (AR-09, AR-10)."""

import re
from pathlib import Path

import pytest

SPEC = Path(__file__).resolve().parents[2] / "services" / "claim-service" / "specs" / "api-spec.md"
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
def openapi(claim_client) -> dict:
    return claim_client.get("/openapi.json").json()


def test_no_missing_or_undocumented_endpoints(openapi) -> None:
    spec = _spec_endpoints()
    impl = {(m.upper(), p) for p, ops in openapi["paths"].items() for m in ops}
    assert len(spec) >= 7
    assert spec - impl == set(), f"specified but not implemented: {spec - impl}"
    assert impl - spec == set(), f"implemented but not specified: {impl - spec}"


@pytest.mark.parametrize(
    ("method", "path", "codes"),
    [
        ("post", "/api/v1/claims", {"201", "404", "409", "422", "503"}),
        ("get", "/api/v1/claims", {"200", "422"}),
        ("get", "/api/v1/claims/{claim_id}", {"200", "404"}),
        ("get", "/api/v1/claims/{claim_id}/history", {"200", "404"}),
        ("post", "/api/v1/claims/{claim_id}/transitions", {"200", "403", "404", "409", "422"}),
    ],
)
def test_documented_status_codes(openapi, method: str, path: str, codes: set[str]) -> None:
    documented = set(openapi["paths"][path][method]["responses"])
    assert codes <= documented, f"{method.upper()} {path} missing {codes - documented}"


def test_staff_only_fields_live_in_staff_view(openapi) -> None:
    """CLM-BR-14: fraud and AI internals are not top-level ClaimResponse fields."""
    claim = set(openapi["components"]["schemas"]["ClaimResponse"]["properties"])
    staff = set(openapi["components"]["schemas"]["StaffView"]["properties"])
    sensitive = {"fraud_risk_score", "fraud_flags", "fraud_review_outcome", "ai_rationale", "prior_claims_12m"}
    assert sensitive <= staff
    assert not sensitive & claim


def test_money_fields_are_strings(openapi) -> None:
    props = openapi["components"]["schemas"]["ClaimResponse"]["properties"]
    assert props["claim_amount"]["type"] == "string"


def test_errors_are_problem_json(claim_client) -> None:
    for method, path, status in (("get", "/api/v1/claims", 401), ("post", "/api/v1/claims", 401)):
        response = claim_client.request(method.upper(), path, json={})
        assert response.status_code == status
        assert response.headers["content-type"].startswith("application/problem+json")
        assert response.json()["correlation_id"] == response.headers["X-Correlation-ID"]
