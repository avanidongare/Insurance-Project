"""Integration tests: consumed events are idempotent and applied correctly (AC-CLM-17)."""

import pytest

from claim_service.domain.errors import ClaimNotFound
from insurance_shared.messaging import EventEnvelope


def _staff(client, adjuster, claim_id: str) -> dict:  # type: ignore[no-untyped-def]
    return client.get(f"/api/v1/claims/{claim_id}", headers=adjuster).json()["staff_view"]


def test_each_event_applies_once(client, adjuster, submit) -> None:
    service = client.app.state.claim_service
    claim = submit(claim_amount="20000.00")
    assessed = EventEnvelope.create(
        "fraud.assessed",
        "fraud-service",
        {
            "claim_id": claim["id"],
            "risk_score": 45,
            "risk_level": "MEDIUM",
            "flags": ["LATE_REPORTING", "EARLY_CLAIM", "EARLY_CLAIM"],
            "requires_manual_review": False,
        },
    )
    assert service.handle_event(assessed) is True
    assert service.handle_event(assessed) is False  # at-least-once redelivery
    view = _staff(client, adjuster, claim["id"])
    assert (view["fraud_risk_score"], view["fraud_risk_level"]) == (45, "MEDIUM")
    assert view["fraud_flags"] == ["EARLY_CLAIM", "LATE_REPORTING"]
    assert view["fraud_assessed_at"] is not None

    review = EventEnvelope.create(
        "fraud.review_completed",
        "fraud-service",
        {"claim_id": claim["id"], "outcome": "CLEARED", "reviewer_id": "adj-2"},
    )
    assert service.handle_event(review) is True and service.handle_event(review) is False
    assert _staff(client, adjuster, claim["id"])["fraud_review_outcome"] == "CLEARED"


def test_policy_cancelled_flags_only_open_claims_of_that_policy(
    client, adjuster, add_policy, submit, transition, deliver
) -> None:
    add_policy("pol-2")
    open_claim = submit()
    other_policy = submit(policy_id="pol-2")
    finished = submit(incident_date="2026-06-01")
    transition(finished["id"], "IN_REVIEW")
    transition(finished["id"], "REJECTED", reason="not covered by policy")

    assert (
        deliver(
            "policy.cancelled", source="policy-service", policy_id="pol-1", customer_id="cust-1", reason="sold vehicle"
        )
        is True
    )
    assert _staff(client, adjuster, open_claim["id"])["policy_cancelled"] is True
    assert _staff(client, adjuster, other_policy["id"])["policy_cancelled"] is False
    assert _staff(client, adjuster, finished["id"])["policy_cancelled"] is False
    # informational only: the open claim keeps its status
    assert client.get(f"/api/v1/claims/{open_claim['id']}", headers=adjuster).json()["status"] == "SUBMITTED"


def test_unknown_claim_raises_for_retry_and_is_not_marked_processed(client) -> None:
    service = client.app.state.claim_service
    orphan = EventEnvelope.create(
        "fraud.assessed",
        "fraud-service",
        {
            "claim_id": "missing",
            "risk_score": 1,
            "risk_level": "LOW",
            "flags": [],
            "requires_manual_review": False,
        },
    )
    with pytest.raises(ClaimNotFound):
        service.handle_event(orphan)
    with pytest.raises(ClaimNotFound):  # still not recorded as processed, so a later retry can succeed
        service.handle_event(orphan)


def test_unexpected_event_type_ignored(client) -> None:
    event = EventEnvelope.create("customer.registered", "customer-service", {"customer_id": "c1"})
    assert client.app.state.claim_service.handle_event(event) is False
