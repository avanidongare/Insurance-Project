"""Coverage check (RAG) through the API — CLM-BR-21..25, AC-CLM-22..26."""

ALCOHOL = "Driver was drunk after a party and hit the divider near the flyover. Bumper and bonnet damaged."
NOT_ALCOHOL = "The driver was not drunk; while reversing I collided with a pillar and dented the rear bumper."


def _coverage(client, claim_id: str, headers):  # type: ignore[no-untyped-def]
    return client.get(f"/api/v1/claims/{claim_id}/coverage", headers=headers)


def test_covered_claim_cites_the_cover_clause(client, submit, adjuster, wording_retriever) -> None:
    """AC-CLM-22."""
    claim = submit()
    assert "coverage" not in claim and claim["staff_view"] is None  # the claim response itself is unchanged
    response = _coverage(client, claim["id"], adjuster)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["verdict"] == "LIKELY_COVERED"
    assert [c["clause_id"] for c in body["cited_clauses"]] == ["OD-1"]
    assert body["cited_clauses"][0]["section"] == "COVER" and body["cited_clauses"][0]["excerpt"]
    assert body["exclusions_triggered"] == [] and body["evidence"] == []
    assert body["wording_version"] == "PW-TEST-COMPREHENSIVE" and body["policy_type"] == "COMPREHENSIVE"
    assert body["retrieved_clause_ids"] == ["OD-1", "OD-3", "EX-1", "CO-1"]
    assert body["ai_backend"] == "rules" and body["prompt_version"].startswith("coverage-check-v")
    assert body["assessed_at"].startswith("2026-06-15")
    # Retrieval got the narrative, the policy type and the AI category (CLM-BR-21).
    call = wording_retriever.calls[-1]
    assert call["policy_type"] == "COMPREHENSIVE" and call["category"] == "COLLISION" and call["k"] == 6
    assert "pillar" in call["query"]


def test_exclusion_negation_and_third_party(client, submit, adjuster, add_policy) -> None:
    """AC-CLM-23."""
    drunk = _coverage(client, submit(description=ALCOHOL, incident_date="2026-06-01")["id"], adjuster).json()
    assert drunk["verdict"] == "LIKELY_NOT_COVERED"
    assert drunk["exclusions_triggered"] == ["EX-1"] and "drunk" in drunk["evidence"]
    assert {"OD-1", "EX-1"} <= {c["clause_id"] for c in drunk["cited_clauses"]}

    sober = _coverage(client, submit(description=NOT_ALCOHOL, incident_date="2026-06-02")["id"], adjuster).json()
    assert sober["verdict"] == "LIKELY_COVERED" and sober["exclusions_triggered"] == []

    add_policy("pol-tp", policy_type="THIRD_PARTY")
    tp = _coverage(client, submit(policy_id="pol-tp")["id"], adjuster).json()
    assert tp["verdict"] == "LIKELY_NOT_COVERED" and tp["exclusions_triggered"] == ["EX-OD"]
    assert tp["wording_version"] == "PW-TEST-THIRD_PARTY"


def test_retrieval_failure_is_non_blocking_and_rerun_recovers(client, submit, adjuster, admin, wording_retriever):  # type: ignore[no-untyped-def]
    """AC-CLM-25."""
    wording_retriever.down = True
    claim = submit()
    assert claim["status"] == "SUBMITTED"
    missing = _coverage(client, claim["id"], adjuster)
    assert missing.status_code == 404 and missing.json()["type"] == "coverage_not_assessed"

    still_down = client.post(f"/api/v1/claims/{claim['id']}/coverage", headers=adjuster)
    assert still_down.status_code == 503 and still_down.json()["type"] == "coverage_check_unavailable"

    wording_retriever.down = False
    rerun = client.post(f"/api/v1/claims/{claim['id']}/coverage", headers=admin)
    assert rerun.status_code == 200 and rerun.json()["verdict"] == "LIKELY_COVERED"
    assert _coverage(client, claim["id"], adjuster).json() == rerun.json()

    wording_retriever.down = True  # a failed re-run keeps the previous assessment
    assert client.post(f"/api/v1/claims/{claim['id']}/coverage", headers=adjuster).status_code == 503
    assert _coverage(client, claim["id"], adjuster).json() == rerun.json()


def test_rerun_replaces_and_never_touches_the_claim(client, submit, adjuster) -> None:
    """AC-CLM-26 / CLM-BR-24: one row per claim; re-running does not change status or version-locked state."""
    claim = submit()
    before = client.get(f"/api/v1/claims/{claim['id']}", headers=adjuster).json()
    for _ in range(2):
        assert client.post(f"/api/v1/claims/{claim['id']}/coverage", headers=adjuster).status_code == 200
    after = client.get(f"/api/v1/claims/{claim['id']}", headers=adjuster).json()
    assert after == before


def test_coverage_is_staff_only(client, submit, customer, adjuster) -> None:
    """AC-CLM-26."""
    claim = submit()
    for method in ("get", "post"):
        response = getattr(client, method)(f"/api/v1/claims/{claim['id']}/coverage", headers=customer)
        assert response.status_code == 403 and response.json()["type"] == "forbidden"
    assert _coverage(client, "no-such-claim", adjuster).json()["type"] == "claim_not_found"
    assert client.post("/api/v1/claims/no-such-claim/coverage", headers=adjuster).status_code == 404
    assert client.get(f"/api/v1/claims/{claim['id']}/coverage").status_code == 401
