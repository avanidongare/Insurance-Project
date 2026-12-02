"""Integration tests: human review, re-open on new evidence, access control (AC-FRD-08..10)."""

from insurance_shared.security import Role


def _review(client, headers, claim_id: str, outcome: str = "CLEARED", notes: str = "Verified with the garage."):  # type: ignore[no-untyped-def]
    return client.post(
        f"/api/v1/fraud/assessments/{claim_id}/review", json={"outcome": outcome, "notes": notes}, headers=headers
    )


def test_review_flow(client, adjuster, submit_claim, bus) -> None:
    """AC-FRD-09."""
    data = submit_claim(amount="150000.00", fir_number="F/1")
    assert _review(client, adjuster, data["claim_id"], notes="ok").status_code == 422
    assert _review(client, adjuster, data["claim_id"], outcome="MAYBE").status_code == 422
    assert _review(client, adjuster, "unknown").json()["type"] == "assessment_not_found"

    response = _review(client, adjuster, data["claim_id"])
    assert response.status_code == 200
    body = response.json()
    assert body["review_status"] == "COMPLETED"
    assert body["review"] == {**body["review"], "outcome": "CLEARED", "reviewer_id": "adj-1", "assessment_version": 1}
    assert bus.of_type("fraud.review_completed")[0].data == {
        "claim_id": data["claim_id"],
        "outcome": "CLEARED",
        "reviewer_id": "adj-1",
        "assessment_version": 1,
    }
    again = _review(client, adjuster, data["claim_id"])
    assert (again.status_code, again.json()["type"]) == (409, "review_already_completed")


def test_reopen_and_final(client, adjuster, submit_claim, upload_event, bus) -> None:
    """AC-FRD-08: CLEARED is re-opened by new evidence; CONFIRMED_FRAUD is final."""
    service = client.app.state.fraud_service
    data = submit_claim(amount="150000.00", fir_number="F/1")
    _review(client, adjuster, data["claim_id"])
    service.handle_event(upload_event(data["claim_id"]))
    reopened = client.get(f"/api/v1/fraud/assessments/{data['claim_id']}", headers=adjuster).json()
    assert (reopened["assessment_version"], reopened["review_status"]) == (2, "PENDING")
    assert reopened["review"]["assessment_version"] == 1  # the old review is kept, but no longer current

    confirmed = _review(client, adjuster, data["claim_id"], "CONFIRMED_FRAUD", "Same FIR used on another claim.")
    assert confirmed.json()["review"]["assessment_version"] == 2
    assert _review(client, adjuster, data["claim_id"]).json()["type"] == "review_already_completed"
    assert [e.data["outcome"] for e in bus.of_type("fraud.review_completed")] == ["CLEARED", "CONFIRMED_FRAUD"]


def test_staff_only(client, token, customer, submit_claim) -> None:
    """AC-FRD-10: customers can never see fraud data."""
    data = submit_claim()
    for method, path in (
        ("GET", "/api/v1/fraud/assessments"),
        ("GET", f"/api/v1/fraud/assessments/{data['claim_id']}"),
        ("POST", f"/api/v1/fraud/assessments/{data['claim_id']}/review"),
    ):
        response = client.request(method, path, headers=customer, json={"outcome": "CLEARED", "notes": "self-clear!"})
        assert (response.status_code, response.json()["type"]) == (403, "forbidden"), path
        assert client.request(method, path).status_code == 401
    assert client.get(f"/api/v1/fraud/assessments/{data['claim_id']}", headers=token(Role.ADMIN)).status_code == 200
    assert client.get("/health").json() == {"status": "ok", "service": "fraud-service"}


def test_service_layer_rejects_customers_too(client, submit_claim) -> None:
    """FRD-BR-08 defence in depth: the use cases refuse customers even if a route forgot its role check."""
    import pytest

    from fraud_service.domain.entities import ReviewOutcome
    from fraud_service.domain.errors import AssessmentNotFound
    from insurance_shared.security import Principal

    data = submit_claim()
    service = client.app.state.fraud_service
    customer = Principal("cust-1", Role.CUSTOMER)  # the claimant themself
    with pytest.raises(AssessmentNotFound):
        service.get(customer, data["claim_id"])
    with pytest.raises(AssessmentNotFound):
        service.list(customer, review_status=None, risk_level=None, requires_manual_review=None, limit=10, offset=0)
    with pytest.raises(AssessmentNotFound):
        service.review(customer, data["claim_id"], ReviewOutcome.CLEARED, "clearing my own claim")
