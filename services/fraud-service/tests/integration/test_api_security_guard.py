"""Integration tests: HTTP security guardrails (SEC-15, FRD-BR-15, AC-FRD-17)."""


def test_review_needs_json_and_responses_carry_headers(client, adjuster, submit_claim) -> None:
    data = submit_claim()
    response = client.post(
        f"/api/v1/fraud/assessments/{data['claim_id']}/review",
        content=b"outcome=CLEARED",
        headers={**adjuster, "Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 415
    listing = client.get("/api/v1/fraud/assessments", headers=adjuster)
    assert listing.headers["x-content-type-options"] == "nosniff"
    assert listing.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
