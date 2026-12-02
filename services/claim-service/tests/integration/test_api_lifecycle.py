"""Integration tests: adjudication lifecycle and approval guards (AC-CLM-09..15)."""


def _type(response) -> str:  # type: ignore[no-untyped-def]
    return response.json()["type"]


def test_full_approval_flow(client, customer, adjuster, submit, transition, deliver, bus) -> None:
    """AC-CLM-09, 10, 11, 13, 15 — every guard in spec order, then close."""
    claim = submit(claim_amount="75000.00", fir_number="MH/BAN/2026/77")
    cid = claim["id"]

    assert transition(cid, "IN_REVIEW", headers=customer).status_code == 403
    assert _type(transition(cid, "APPROVED")) == "invalid_state_transition"

    review = transition(cid, "IN_REVIEW")
    assert review.status_code == 200
    assert review.json()["staff_view"]["adjuster_id"] == "adj-1"

    assert _type(transition(cid, "APPROVED")) == "fir_document_required"
    deliver("document.validated", document_id="d1", claim_id=cid, doc_type="FIR", is_valid=False, issues=["UNREADABLE"])
    deliver("document.validated", document_id="d2", claim_id=cid, doc_type="PHOTO", is_valid=True, issues=[])
    assert _type(transition(cid, "APPROVED")) == "fir_document_required"
    deliver("document.validated", document_id="d3", claim_id=cid, doc_type="FIR", is_valid=True, issues=[])
    assert client.get(f"/api/v1/claims/{cid}", headers=customer).json()["fir_document_received"] is True

    assert _type(transition(cid, "APPROVED")) == "fraud_assessment_pending"
    deliver("fraud.assessed", claim_id=cid, risk_score=15, risk_level="LOW", flags=[], requires_manual_review=False)

    for bad in ("0.00", "75000.01"):
        assert _type(transition(cid, "APPROVED", approved_amount=bad)) == "invalid_approved_amount"
    approved = transition(cid, "APPROVED", approved_amount="70000.00")
    assert approved.status_code == 200
    assert (approved.json()["status"], approved.json()["approved_amount"]) == ("APPROVED", "70000.00")

    assert _type(transition(cid, "CLOSED")) == "settlement_reference_required"
    closed = transition(cid, "CLOSED", settlement_reference="NEFT-2026-000123")
    assert closed.status_code == 200
    assert closed.json()["closed_at"] is not None
    assert _type(transition(cid, "IN_REVIEW")) == "invalid_state_transition"

    history = client.get(f"/api/v1/claims/{cid}/history", headers=customer).json()
    assert [h["to_status"] for h in history] == ["SUBMITTED", "IN_REVIEW", "APPROVED", "CLOSED"]
    changes = [(e.data["from_status"], e.data["to_status"]) for e in bus.of_type("claim.status_changed")]
    assert changes == [("SUBMITTED", "IN_REVIEW"), ("IN_REVIEW", "APPROVED"), ("APPROVED", "CLOSED")]


def test_approval_defaults_to_claim_amount(submit, transition, make_ready_for_approval) -> None:
    claim = submit(claim_amount="20000.00")
    make_ready_for_approval(claim, fir_doc=False)  # ≤ ₹50,000: no FIR document needed
    assert transition(claim["id"], "APPROVED").json()["approved_amount"] == "20000.00"


def test_fraud_review_flow(submit, transition, deliver, make_ready_for_approval) -> None:
    """AC-CLM-12 / BR-04: review required -> pending until CLEARED."""
    claim = submit(claim_amount="150000.00", fir_number="F/150")
    make_ready_for_approval(claim)
    assert _type(transition(claim["id"], "APPROVED")) == "fraud_review_pending"
    deliver("fraud.review_completed", claim_id=claim["id"], outcome="CLEARED", reviewer_id="adj-9")
    assert transition(claim["id"], "APPROVED").status_code == 200


def test_confirmed_fraud_blocks_approval_permanently(submit, transition, deliver, make_ready_for_approval) -> None:
    """AC-CLM-12 + v1.2: CONFIRMED_FRAUD is final even if a CLEARED arrives later."""
    claim = submit(claim_amount="150000.00", fir_number="F/151")
    make_ready_for_approval(claim)
    deliver("fraud.review_completed", claim_id=claim["id"], outcome="CONFIRMED_FRAUD", reviewer_id="adj-9")
    assert _type(transition(claim["id"], "APPROVED")) == "fraud_confirmed"
    deliver("fraud.review_completed", claim_id=claim["id"], outcome="CLEARED", reviewer_id="adj-9")
    assert _type(transition(claim["id"], "APPROVED")) == "fraud_confirmed"
    assert transition(claim["id"], "REJECTED", reason="Fraud confirmed by investigation").status_code == 200


def test_reassessment_reopens_review(client, adjuster, submit, transition, deliver, make_ready_for_approval) -> None:
    """AC-CLM-21 (v1.2): a CLEARED review of v1 does not cover assessment v2."""
    claim = submit(claim_amount="150000.00", fir_number="F/152")
    make_ready_for_approval(claim)  # fraud.assessed v1 (default version)
    deliver(
        "fraud.review_completed", claim_id=claim["id"], outcome="CLEARED", reviewer_id="adj-9", assessment_version=1
    )
    deliver(
        "fraud.assessed",
        claim_id=claim["id"],
        assessment_version=2,
        risk_score=55,
        risk_level="MEDIUM",
        flags=["DUPLICATE_DOCUMENT"],
        requires_manual_review=True,
    )
    assert _type(transition(claim["id"], "APPROVED")) == "fraud_review_pending"

    deliver(
        "fraud.assessed",
        claim_id=claim["id"],
        assessment_version=1,
        risk_score=10,
        risk_level="LOW",
        flags=[],
        requires_manual_review=False,
    )  # late, stale delivery
    staff = client.get(f"/api/v1/claims/{claim['id']}", headers=adjuster).json()["staff_view"]
    assert (staff["fraud_assessment_version"], staff["fraud_risk_score"]) == (2, 55)

    deliver(
        "fraud.review_completed", claim_id=claim["id"], outcome="CLEARED", reviewer_id="adj-9", assessment_version=2
    )
    assert transition(claim["id"], "APPROVED").status_code == 200


def test_reject_flow(client, customer, admin, submit, transition) -> None:
    """AC-CLM-14 / BR-08; ADMIN may adjudicate too."""
    claim = submit()
    transition(claim["id"], "IN_REVIEW", headers=admin)
    for body in ({}, {"reason": "no"}, {"reason": "   "}):
        assert _type(transition(claim["id"], "REJECTED", **body)) == "rejection_reason_required"
    rejected = transition(claim["id"], "REJECTED", reason="Damage pre-dates the policy start")
    assert rejected.status_code == 200
    seen_by_customer = client.get(f"/api/v1/claims/{claim['id']}", headers=customer).json()
    assert seen_by_customer["rejection_reason"] == "Damage pre-dates the policy start"
    assert transition(claim["id"], "CLOSED").status_code == 200
    history = client.get(f"/api/v1/claims/{claim['id']}/history", headers=customer).json()
    assert history[2]["reason"] == "Damage pre-dates the policy start"
    assert history[1]["actor_id"] == "admin-1"


def test_transition_validation(client, submit, transition) -> None:
    claim = submit()
    assert transition(claim["id"], "SUBMITTED").status_code == 422
    assert transition(claim["id"], "BOGUS").status_code == 422
    assert transition("unknown", "IN_REVIEW").status_code == 404
