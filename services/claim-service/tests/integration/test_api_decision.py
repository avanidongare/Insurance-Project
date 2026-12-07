"""Integration tests: AI decision recommendation (FR-CLM-08, AC-CLM-31..37)."""

import uuid

import pytest
from fastapi.testclient import TestClient

from claim_service.main import create_app

INJURY = "Collided with a pillar while reversing; my passenger hurt her wrist and was treated at Ruby Hall."


def _recommend(client, claim_id: str, headers):  # type: ignore[no-untyped-def]
    return client.post(f"/api/v1/claims/{claim_id}/decision-recommendation", headers=headers)


def _doc(deliver, claim_id: str, doc_type: str, *, valid: bool = True, document_id: str | None = None, issues=()):  # type: ignore[no-untyped-def]
    deliver(
        "document.validated",
        document_id=document_id or str(uuid.uuid4()),
        claim_id=claim_id,
        doc_type=doc_type,
        is_valid=valid,
        issues=list(issues),
    )


def _assessed(deliver, claim_id: str, *, score: int = 10, review: bool = False) -> None:  # type: ignore[no-untyped-def]
    level = "HIGH" if score >= 70 else "LOW"
    deliver(
        "fraud.assessed", claim_id=claim_id, risk_score=score, risk_level=level, flags=[], requires_manual_review=review
    )


@pytest.fixture
def in_review(submit, transition, deliver):  # type: ignore[no-untyped-def]
    """A submitted claim moved to IN_REVIEW with a low-risk fraud assessment."""

    def _make(**overrides: object) -> dict:
        claim = submit(**overrides)
        assert transition(claim["id"], "IN_REVIEW").status_code == 200
        _assessed(deliver, claim["id"])
        return claim

    return _make


def _codes(body: dict) -> set[str]:
    return {r["code"] for r in body["reasons"]}


def test_injury_flag_round_trip(submit, bus) -> None:
    """AC-CLM-31."""
    injured = submit(injury_involved=True, description=INJURY)
    assert injured["injury_involved"] is True
    assert bus.of_type("claim.submitted")[-1].data["injury_involved"] is True
    plain = submit(incident_date="2026-06-11")
    assert plain["injury_involved"] is False
    assert bus.of_type("claim.submitted")[-1].data["injury_involved"] is False


def test_accept_with_all_five_inputs(client, adjuster, in_review, deliver, customer_gateway) -> None:
    """AC-CLM-33: customer, policy, medical documents, claim history and accident report all feed the result."""
    claim = in_review(injury_involved=True, description=INJURY)
    _doc(deliver, claim["id"], "ACCIDENT_REPORT")
    _doc(deliver, claim["id"], "HOSPITAL_BILL")
    _doc(deliver, claim["id"], "PHOTO")

    response = _recommend(client, claim["id"], adjuster)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["recommendation"] == "ACCEPT"
    assert {"MEDICAL_EVIDENCE_VALID", "ACCIDENT_REPORT_VALID", "COVERAGE_CONFIRMED", "CLEAN_CLAIM_HISTORY"} <= _codes(
        body
    )
    assert body["missing_information"] == [] and body["guard_violations"] == []
    assert (body["ai_backend"], body["requested_by"]) == ("rules", "adj-1")
    assert body["prompt_version"].startswith("claim-decision-v")
    inputs = body["inputs"]
    assert inputs["customer"] == {"status": "ACTIVE", "customer_since": "2024-01-10"}
    assert inputs["policy"]["policy_type"] == "COMPREHENSIVE" and inputs["policy"]["sum_insured"] == "500000.00"
    assert inputs["medical_documents"] == [{"doc_type": "HOSPITAL_BILL", "is_valid": True, "issues": []}]
    assert inputs["accident_reports"] == [{"doc_type": "ACCIDENT_REPORT", "is_valid": True, "issues": []}]
    assert inputs["claim_history"] == {"total": 0, "last_12_months": 0, "rejected": 0, "confirmed_fraud": 0}
    assert customer_gateway.calls == [claim["customer_id"]] * 2  # KYC at submission (CLM-BR-37) + decision input

    stored = client.get(f"/api/v1/claims/{claim['id']}/decision-recommendation", headers=adjuster).json()
    assert stored == body
    assert client.get(f"/api/v1/claims/{claim['id']}", headers=adjuster).json()["status"] == "IN_REVIEW"  # BR-13


def test_document_facts_projection(client, adjuster, in_review, deliver) -> None:
    """AC-CLM-32: every type recorded; a later event for the same document replaces it; duplicates applied once."""
    claim = in_review(injury_involved=True, description=INJURY)
    _doc(deliver, claim["id"], "MEDICAL_REPORT", valid=False, document_id="m1", issues=["DATE_INCONSISTENT"])
    _doc(deliver, claim["id"], "ACCIDENT_REPORT", valid=False, document_id="a1", issues=["DATE_INCONSISTENT"])
    body = _recommend(client, claim["id"], adjuster).json()
    assert body["recommendation"] == "REFER"
    assert {"MEDICAL_EVIDENCE_INVALID", "ACCIDENT_REPORT_INVALID"} <= _codes(body)
    assert body["missing_information"] == ["MEDICAL_DOCUMENT", "ACCIDENT_REPORT"]

    _doc(deliver, claim["id"], "MEDICAL_REPORT", valid=True, document_id="m1")  # manual verification overrides
    _doc(deliver, claim["id"], "ACCIDENT_REPORT", valid=True, document_id="a2")  # corrected re-upload
    body = _recommend(client, claim["id"], adjuster).json()
    assert body["inputs"]["medical_documents"] == [{"doc_type": "MEDICAL_REPORT", "is_valid": True, "issues": []}]
    assert len(body["inputs"]["accident_reports"]) == 2
    assert body["recommendation"] == "ACCEPT"


def test_reject_on_confirmed_fraud(client, adjuster, in_review, deliver) -> None:
    """AC-CLM-34."""
    claim = in_review()
    deliver("fraud.review_completed", claim_id=claim["id"], outcome="CONFIRMED_FRAUD", reviewer_id="adj-2")
    body = _recommend(client, claim["id"], adjuster).json()
    assert body["recommendation"] == "REJECT"
    assert body["reasons"][0]["code"] == "FRAUD_CONFIRMED"


def test_reject_on_policy_exclusion(client, adjuster, in_review) -> None:
    """AC-CLM-34: the coverage check found an exclusion (EX-1, alcohol)."""
    claim = in_review(description="I was drunk and collided with a pillar while reversing. Rear bumper damaged.")
    body = _recommend(client, claim["id"], adjuster).json()
    assert body["recommendation"] == "REJECT"
    assert "COVERAGE_EXCLUSION" in _codes(body)


def test_refer_cases(client, adjuster, in_review, deliver, customer_gateway, add_policy) -> None:
    """AC-CLM-35: missing medical evidence, missing accident report, pending fraud review, customer-service down."""
    injured = in_review(injury_involved=True, description=INJURY)
    _doc(deliver, injured["id"], "ACCIDENT_REPORT")
    body = _recommend(client, injured["id"], adjuster).json()
    assert (body["recommendation"], body["missing_information"]) == ("REFER", ["MEDICAL_DOCUMENT"])
    assert "MEDICAL_EVIDENCE_MISSING" in _codes(body)

    collision = in_review(incident_date="2026-06-11", claim_amount="75000.00", fir_number="MH/BAN/2026/77")
    _doc(deliver, collision["id"], "FIR")
    body = _recommend(client, collision["id"], adjuster).json()
    assert body["recommendation"] == "REFER" and "ACCIDENT_REPORT_MISSING" in _codes(body)

    big = in_review(incident_date="2026-06-12", claim_amount="150000.00", fir_number="MH/BAN/2026/78")
    _assessed(deliver, big["id"], score=40, review=True)  # newer assessment requiring review
    _doc(deliver, big["id"], "FIR")
    _doc(deliver, big["id"], "ACCIDENT_REPORT")
    body = _recommend(client, big["id"], adjuster).json()
    assert body["recommendation"] == "REFER" and "FRAUD_REVIEW_PENDING" in _codes(body)

    customer_gateway.down = True
    response = _recommend(client, injured["id"], adjuster)
    assert response.status_code == 200  # not an error: the input is reported missing
    assert response.json()["inputs"]["customer"] is None
    assert "CUSTOMER_PROFILE_UNAVAILABLE" in _codes(response.json())


def test_claim_history_feeds_the_recommendation(client, adjuster, submit, in_review, deliver, transition) -> None:
    """CLM-BR-31 input 4: an earlier claim confirmed as fraud makes the next one REFER."""
    earlier = submit(incident_date="2026-05-02")
    deliver(
        "fraud.assessed",
        claim_id=earlier["id"],
        risk_score=90,
        risk_level="HIGH",
        flags=[],
        requires_manual_review=True,
    )
    deliver("fraud.review_completed", claim_id=earlier["id"], outcome="CONFIRMED_FRAUD", reviewer_id="adj-2")
    assert transition(earlier["id"], "IN_REVIEW").status_code == 200
    assert transition(earlier["id"], "REJECTED", reason="Confirmed staged accident").status_code == 200

    claim = in_review()
    body = _recommend(client, claim["id"], adjuster).json()
    assert body["inputs"]["claim_history"] == {"total": 1, "last_12_months": 1, "rejected": 1, "confirmed_fraud": 1}
    assert body["recommendation"] == "REFER" and "PRIOR_CONFIRMED_FRAUD" in _codes(body)


def test_adjuster_agreement_is_recorded(client, adjuster, in_review, transition, customer_gateway) -> None:
    """AC-CLM-37: confirm (ACCEPT -> APPROVED), override (ACCEPT -> REJECTED), nothing to agree with after REFER."""
    url = "/api/v1/claims/{}/decision-recommendation"
    confirmed = in_review()
    assert _recommend(client, confirmed["id"], adjuster).json()["recommendation"] == "ACCEPT"
    assert transition(confirmed["id"], "APPROVED").status_code == 200
    stored = client.get(url.format(confirmed["id"]), headers=adjuster).json()
    assert (stored["adjuster_decision"], stored["adjuster_agreed"]) == ("APPROVED", True)

    overridden = in_review(incident_date="2026-06-11")
    _recommend(client, overridden["id"], adjuster)
    assert transition(overridden["id"], "REJECTED", reason="Damage pre-dates the policy").status_code == 200
    stored = client.get(url.format(overridden["id"]), headers=adjuster).json()
    assert (stored["adjuster_decision"], stored["adjuster_agreed"]) == ("REJECTED", False)

    referred = in_review(incident_date="2026-06-12")
    customer_gateway.down = True
    assert _recommend(client, referred["id"], adjuster).json()["recommendation"] == "REFER"
    assert transition(referred["id"], "APPROVED").status_code == 200
    stored = client.get(url.format(referred["id"]), headers=adjuster).json()
    assert (stored["adjuster_decision"], stored["adjuster_agreed"]) == ("APPROVED", None)


def test_recommendation_never_bypasses_approval_guards(client, adjuster, in_review, transition, deliver) -> None:
    """AC-CLM-37 / BR-13: even after a recommendation, approval needs every CLM-BR-10 guard."""
    claim = in_review(claim_amount="75000.00", fir_number="MH/BAN/2026/77")
    _recommend(client, claim["id"], adjuster)
    assert transition(claim["id"], "APPROVED").json()["type"] == "fir_document_required"


def test_access_and_state_errors(client, customer, adjuster, admin, submit, in_review, transition) -> None:
    """AC-CLM-36."""
    submitted = submit(incident_date="2026-06-09")
    response = _recommend(client, submitted["id"], adjuster)
    assert (response.status_code, response.json()["type"]) == (409, "decision_not_applicable")

    claim = in_review()
    url = f"/api/v1/claims/{claim['id']}/decision-recommendation"
    assert client.get(url, headers=adjuster).json()["type"] == "decision_not_recommended"
    assert client.get(url, headers=customer).status_code == 403
    assert client.post(url, headers=customer).status_code == 403
    assert _recommend(client, "unknown", admin).json()["type"] == "claim_not_found"
    assert _recommend(client, claim["id"], admin).status_code == 200  # ADMIN is staff

    assert transition(claim["id"], "APPROVED").status_code == 200
    assert _recommend(client, claim["id"], adjuster).status_code == 409  # APPROVED: no longer applicable


def test_disabled_backend_returns_503(
    settings, clock, gateway, customer_gateway, customer, adjuster, add_policy
) -> None:
    """AC-CLM-36: DECISION_AI_BACKEND=off -> 503, nothing stored."""
    off = settings.model_copy(update={"decision_ai_backend": "off"})
    app = create_app(off, clock=clock, policy_gateway=gateway, coverage_checker=None, customer_gateway=customer_gateway)
    add_policy()
    with TestClient(app) as client:
        claim = client.post(
            "/api/v1/claims",
            headers=customer,
            json={
                "policy_id": "pol-1",
                "incident_date": "2026-06-10",
                "incident_location": "Baner Road, Pune",
                "description": "While reversing out of the parking lot I collided with a pillar. Bumper damaged.",
                "claim_amount": "18000.00",
            },
        ).json()
        client.post(f"/api/v1/claims/{claim['id']}/transitions", headers=adjuster, json={"to_status": "IN_REVIEW"})
        response = _recommend(client, claim["id"], adjuster)
        assert (response.status_code, response.json()["type"]) == (503, "decision_recommendation_unavailable")
        url = f"/api/v1/claims/{claim['id']}/decision-recommendation"
        assert client.get(url, headers=adjuster).status_code == 404


class _BrokenLLM:
    """An LLM provider that is down (timeout / network / refusal)."""

    backend_name = "azure_openai"
    model = "gpt-4o"

    def complete_json(self, system: str, user: str, output_model: type) -> object:
        raise TimeoutError("Azure OpenAI did not answer")


def test_llm_failure_falls_back_to_rules(
    settings, clock, gateway, customer_gateway, customer, adjuster, add_policy
) -> None:
    """AC-CLM-40 (CLM-BR-36): the LLM provider fails -> the rules answer is stored as rules-fallback, no 5xx."""
    from claim_service.infrastructure.decision import AgentDecisionRecommender

    recommender = AgentDecisionRecommender("llm", llm=_BrokenLLM())
    app = create_app(
        settings,
        clock=clock,
        policy_gateway=gateway,
        coverage_checker=None,
        customer_gateway=customer_gateway,
        decision_recommender=recommender,
    )
    add_policy()
    with TestClient(app) as client:
        claim = client.post(
            "/api/v1/claims",
            headers=customer,
            json={
                "policy_id": "pol-1",
                "incident_date": "2026-06-10",
                "incident_location": "Baner Road, Pune",
                "description": "While reversing out of the parking lot I collided with a pillar. Bumper damaged.",
                "claim_amount": "18000.00",
            },
        ).json()
        client.post(f"/api/v1/claims/{claim['id']}/transitions", headers=adjuster, json={"to_status": "IN_REVIEW"})
        response = _recommend(client, claim["id"], adjuster)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ai_backend"] == "rules-fallback"
        assert body["recommendation"] == "REFER"  # no fraud assessment yet: the rules answer, not a guess
