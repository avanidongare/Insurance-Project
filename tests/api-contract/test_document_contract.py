"""API contract tests: document-service OpenAPI must match services/document-service/specs/api-spec.md."""

import re
from pathlib import Path

import pytest

SPEC = Path(__file__).resolve().parents[2] / "services" / "document-service" / "specs" / "api-spec.md"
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
def openapi(document_client) -> dict:
    return document_client.get("/openapi.json").json()


def test_no_missing_or_undocumented_endpoints(openapi) -> None:
    spec = _spec_endpoints()
    impl = {(m.upper(), p) for p, ops in openapi["paths"].items() for m in ops}
    assert len(spec) >= 7
    assert spec - impl == set(), f"specified but not implemented: {spec - impl}"
    assert impl - spec == set(), f"implemented but not specified: {impl - spec}"


@pytest.mark.parametrize(
    ("method", "path", "codes"),
    [
        ("post", "/api/v1/claims/{claim_id}/documents", {"201", "404", "409", "413", "415", "422"}),
        ("get", "/api/v1/claims/{claim_id}/documents", {"200", "404"}),
        ("get", "/api/v1/documents/{document_id}", {"200", "404"}),
        ("get", "/api/v1/documents/{document_id}/content", {"200", "404", "500"}),
        ("post", "/api/v1/documents/{document_id}/verification", {"200", "403", "404", "422"}),
    ],
)
def test_documented_status_codes(openapi, method: str, path: str, codes: set[str]) -> None:
    documented = set(openapi["paths"][path][method]["responses"])
    assert codes <= documented, f"{method.upper()} {path} missing {codes - documented}"


def test_upload_is_multipart_with_required_fields(openapi) -> None:
    body = openapi["paths"]["/api/v1/claims/{claim_id}/documents"]["post"]["requestBody"]
    assert "multipart/form-data" in body["content"]
    ref = body["content"]["multipart/form-data"]["schema"]["$ref"].rsplit("/", 1)[-1]
    assert set(openapi["components"]["schemas"][ref]["required"]) == {"file", "doc_type"}


def test_staff_only_fields_live_in_staff_view(openapi) -> None:
    top = set(openapi["components"]["schemas"]["DocumentResponse"]["properties"])
    staff = set(openapi["components"]["schemas"]["DocumentStaffView"]["properties"])
    sensitive = {"extracted_fields", "duplicate_document", "validated_by"}
    assert sensitive <= staff and not sensitive & top


def test_errors_are_problem_json(document_client) -> None:
    response = document_client.get("/api/v1/documents/x")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["correlation_id"] == response.headers["X-Correlation-ID"]
