"""Integration tests: scoring on claim.submitted, thresholds, fail-safety, review queue (AC-FRD-01..06, 11)."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from fraud_service.main import create_app
from insurance_shared.messaging import EventEnvelope


def test_claim_submitted_creates_assessment(client, adjuster, submit_claim, make_claim_data, bus) -> None:
    """AC-FRD-01, AC-FRD-02."""
    data = submit_claim()
    body = client.get(f"/api/v1/fraud/assessments/{data['claim_id']}", headers=adjuster).json()
    assert (body["assessment_version"], body["risk_score"], body["risk_level"], body["flags"]) == (1, 0, "LOW", [])
    assert (body["review_status"], body["backend"], body["review"]) == ("NOT_REQUIRED", "rules", None)
    assert [v["trigger"] for v in body["versions"]] == ["CLAIM_SUBMITTED"]
    assert bus.of_type("fraud.assessed")[0].data == {
        "claim_id": data["claim_id"],
        "assessment_version": 1,
        "risk_score": 0,
        "risk_level": "LOW",
        "flags": [],
        "requires_manual_review": False,
    }

    service = client.app.state.fraud_service
    redelivered = EventEnvelope.create("claim.submitted", "claim-service", data)
    assert service.handle_event(redelivered) is True  # new event id, but the claim is already assessed
    assert len(bus.of_type("fraud.assessed")) == 1


def test_high_risk_claim_requires_review(client, adjuster, submit_claim) -> None:
    """AC-FRD-03 (same facts as dataset case FD-002)."""
    data = submit_claim(
        amount="480000.00",
        policy_start_date="2026-09-20",
        incident_date="2026-10-05",
        reported_date="2026-10-06",
        incident_time="01:30",
        has_witness=False,
        description="Car caught fire on a lonely road at night, completely burnt.",
        category="FIRE",
    )
    body = client.get(f"/api/v1/fraud/assessments/{data['claim_id']}", headers=adjuster).json()
    assert {f["code"] for f in body["flags"]} == {
        "EARLY_CLAIM",
        "HIGH_AMOUNT_RATIO",
        "MISSING_FIR",
        "NIGHT_INCIDENT_NO_WITNESS",
        "ABOVE_REVIEW_THRESHOLD",
    }
    assert (body["risk_score"], body["risk_level"], body["review_status"]) == (70, "HIGH", "PENDING")
    assert all(f["reason"] for f in body["flags"])  # explainable (FR-FRD-01)


def test_amount_threshold_is_configurable(settings, clock, make_claim_data, token) -> None:
    """AC-FRD-04 / BR-04: the same ₹60,000 clean claim, two thresholds."""
    for threshold, expected in (("100000.00", False), ("50000.00", True)):
        cfg = settings.model_copy(
            update={
                "fraud_review_amount_threshold": Decimal(threshold),  # copy skips validation
                "database_url": settings.database_url.replace(".db", f"{threshold[:3]}.db"),
            }
        )
        with TestClient(create_app(cfg, clock=clock)) as c:
            data = make_claim_data(amount="60000.00", fir_number="F/1")
            c.app.state.fraud_service.handle_event(EventEnvelope.create("claim.submitted", "claim-service", data))
            assert c.app.state.publisher.of_type("fraud.assessed")[0].data["requires_manual_review"] is expected


def test_scoring_failure_raises_for_retry(settings, clock, make_claim_data, token) -> None:
    """AC-FRD-06: no guessed score is ever stored."""

    class Broken:
        def assess(self, facts, *, duplicate_document):  # type: ignore[no-untyped-def]
            raise RuntimeError("rules engine crashed")

    with TestClient(create_app(settings, clock=clock, assessor=Broken())) as c:
        data = make_claim_data()
        with pytest.raises(RuntimeError):
            c.app.state.fraud_service.handle_event(EventEnvelope.create("claim.submitted", "claim-service", data))
        response = c.get(f"/api/v1/fraud/assessments/{data['claim_id']}", headers=token())
        assert response.json()["type"] == "assessment_not_found"
        assert c.app.state.publisher.of_type("fraud.assessed") == []


def test_review_queue(client, adjuster, submit_claim) -> None:
    """AC-FRD-11."""
    low = submit_claim()
    mid = submit_claim(amount="150000.00", fir_number="F/1")  # above amount threshold, score 0
    high = submit_claim(
        amount="480000.00",
        policy_start_date="2026-09-20",
        incident_date="2026-10-05",
        reported_date="2026-10-06",
        incident_time="01:30",
        has_witness=False,
        category="FIRE",
        description="Car caught fire on a lonely road at night, completely burnt.",
    )

    def ids(query: str) -> list[str]:
        return [
            a["claim_id"] for a in client.get(f"/api/v1/fraud/assessments?{query}", headers=adjuster).json()["items"]
        ]

    assert ids("review_status=PENDING") == [high["claim_id"], mid["claim_id"]]  # highest risk first
    assert ids("risk_level=HIGH") == [high["claim_id"]]
    assert ids("requires_manual_review=false") == [low["claim_id"]]
    assert client.get("/api/v1/fraud/assessments", headers=adjuster).json()["total"] == 3
    assert client.get("/api/v1/fraud/assessments?review_status=BOGUS", headers=adjuster).status_code == 422
