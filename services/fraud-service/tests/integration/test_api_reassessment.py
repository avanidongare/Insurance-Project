"""Integration tests: duplicate-document re-assessment (AC-FRD-07, 12)."""

import pytest

from fraud_service.domain.errors import AssessmentNotFound


def test_duplicate_document_reassesses(client, adjuster, submit_claim, upload_event, bus) -> None:
    service = client.app.state.fraud_service
    data = submit_claim()

    assert service.handle_event(upload_event(data["claim_id"], duplicate=False)) is True
    assert len(bus.of_type("fraud.assessed")) == 1  # not a duplicate: nothing changes

    duplicate = upload_event(data["claim_id"])
    assert service.handle_event(duplicate) is True
    assert service.handle_event(duplicate) is False  # redelivery
    assert service.handle_event(upload_event(data["claim_id"])) is True  # a second duplicate file: already counted

    events = bus.of_type("fraud.assessed")
    assert [e.data["assessment_version"] for e in events] == [1, 2]
    assert events[1].data["flags"] == ["DUPLICATE_DOCUMENT"] and events[1].data["risk_score"] == 30

    body = client.get(f"/api/v1/fraud/assessments/{data['claim_id']}", headers=adjuster).json()
    assert body["assessment_version"] == 2
    assert [(v["assessment_version"], v["trigger"], v["risk_score"]) for v in body["versions"]] == [
        (1, "CLAIM_SUBMITTED", 0),
        (2, "DUPLICATE_DOCUMENT", 30),
    ]


def test_duplicate_for_unknown_claim_raises(client, upload_event) -> None:
    with pytest.raises(AssessmentNotFound):
        client.app.state.fraud_service.handle_event(upload_event("not-yet-assessed"))
