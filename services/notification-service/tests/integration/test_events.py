"""Integration: event consumption → notifications and deliveries (temp SQLite, recording senders)."""

import logging

import pytest

from insurance_shared.errors import NotFound

EMAIL = "meera@example.com"


def _deliveries(db, template: str) -> dict[str, tuple]:  # type: ignore[no-untyped-def]
    rows = db(
        "SELECT d.channel, d.status, d.reason FROM deliveries d JOIN notifications n ON n.id = d.notification_id "
        "WHERE n.template = :template",
        template=template,
    )
    return {channel: (status, reason) for channel, status, reason in rows}


def test_registration_creates_welcome(deliver, db, email_sender) -> None:
    """AC-NOT-01."""
    assert deliver("customer.registered") is True
    assert db("SELECT id, email, active FROM recipients") == [("cust-1", EMAIL, 1)]
    assert db("SELECT customer_id, template, reference_type, in_app FROM notifications") == [
        ("cust-1", "CUSTOMER_WELCOME", "CUSTOMER", 1)
    ]
    assert _deliveries(db, "CUSTOMER_WELCOME") == {"EMAIL": ("SENT", None), "IN_APP": ("SENT", None)}
    assert email_sender.sent == [("cust-1", "CUSTOMER_WELCOME")]


def test_redelivery_is_idempotent(deliver, db, email_sender, make_event) -> None:
    """AC-NOT-02, NOT-BR-02."""
    envelope = make_event("customer.registered")
    assert deliver(envelope) is True
    assert deliver(envelope) is False
    assert db("SELECT COUNT(*) FROM notifications") == [(1,)]
    assert db("SELECT COUNT(*) FROM deliveries") == [(2,)]
    assert len(email_sender.sent) == 1


def test_policy_and_claim_events(deliver, db) -> None:
    """AC-NOT-03, AC-NOT-04."""
    deliver("customer.registered")
    for event_type in ("policy.purchased", "policy.renewed", "policy.cancelled", "policy.expired",
                       "claim.submitted", "claim.status_changed"):  # fmt: skip
        assert deliver(event_type) is True
    rows = dict(db("SELECT template, title FROM notifications"))
    assert rows["POLICY_PURCHASED"] == "Policy POL-2026-00000001 is active"
    assert rows["POLICY_CANCELLED"] == "Policy POL-2026-00000001 cancelled"
    assert rows["CLAIM_SUBMITTED"] == "Claim CLM-2026-0000AB12 received"
    assert rows["CLAIM_STATUS_CHANGED"] == "Claim CLM-2026-0000AB12 is now APPROVED"
    assert _deliveries(db, "CLAIM_STATUS_CHANGED") == {
        "EMAIL": ("SENT", None), "SMS": ("SKIPPED", "no_contact"), "IN_APP": ("SENT", None),
    }  # fmt: skip
    assert db("SELECT id, customer_id, claim_number FROM claim_refs") == [("clm-1", "cust-1", "CLM-2026-0000AB12")]


def test_unknown_recipient_skips_email(deliver, db, email_sender) -> None:
    """AC-NOT-05."""
    assert deliver("policy.purchased") is True
    assert _deliveries(db, "POLICY_PURCHASED") == {"EMAIL": ("SKIPPED", "no_contact"), "IN_APP": ("SENT", None)}
    assert email_sender.sent == []


def test_deactivation(deliver, db, email_sender) -> None:
    """AC-NOT-06, NOT-BR-07."""
    deliver("customer.registered")
    deliver("customer.deactivated")
    assert _deliveries(db, "ACCOUNT_DEACTIVATED") == {"EMAIL": ("SENT", None)}
    assert db("SELECT in_app FROM notifications WHERE template = 'ACCOUNT_DEACTIVATED'") == [(0,)]
    deliver("policy.expired")
    assert _deliveries(db, "POLICY_EXPIRED")["EMAIL"] == ("SKIPPED", "recipient_inactive")
    assert [t for _, t in email_sender.sent] == ["CUSTOMER_WELCOME", "ACCOUNT_DEACTIVATED"]


def test_deactivation_before_registration_stays_inactive(deliver, db) -> None:
    """AC-NOT-06: out-of-order delivery (NOT-BR-05)."""
    deliver("customer.deactivated")
    deliver("customer.registered")
    assert db("SELECT email, active FROM recipients") == [(EMAIL, 0)]
    assert _deliveries(db, "CUSTOMER_WELCOME")["EMAIL"] == ("SKIPPED", "recipient_inactive")


def test_sender_failure_is_recorded(deliver, db, email_sender) -> None:
    """AC-NOT-07, NOT-BR-08."""
    email_sender.fail = True
    assert deliver("customer.registered") is True
    assert _deliveries(db, "CUSTOMER_WELCOME") == {"EMAIL": ("FAILED", "sender_error"), "IN_APP": ("SENT", None)}


def test_fraud_review_cleared_is_neutral(deliver, db) -> None:
    """AC-NOT-08, NOT-BR-09."""
    deliver("claim.submitted")
    assert deliver("fraud.review_completed") is True
    rows = db("SELECT customer_id, title, body FROM notifications WHERE template = 'CLAIM_VERIFICATION_COMPLETED'")
    assert len(rows) == 1 and rows[0][0] == "cust-1"
    assert "fraud" not in f"{rows[0][1]} {rows[0][2]}".lower()
    assert _deliveries(db, "CLAIM_VERIFICATION_COMPLETED") == {"IN_APP": ("SENT", None)}


def test_fraud_review_confirmed_sends_nothing(deliver, db) -> None:
    """AC-NOT-08, NOT-BR-09."""
    deliver("claim.submitted")
    assert deliver("fraud.review_completed", outcome="CONFIRMED_FRAUD") is True
    assert db("SELECT template FROM notifications") == [("CLAIM_SUBMITTED",)]
    assert db("SELECT event_type FROM processed_events WHERE event_type = 'fraud.review_completed'") == [
        ("fraud.review_completed",)
    ]


def test_fraud_review_unknown_claim_raises(deliver, db) -> None:
    """AC-NOT-09, NOT-BR-10."""
    with pytest.raises(NotFound):
        deliver("fraud.review_completed")
    assert db("SELECT COUNT(*) FROM notifications") == [(0,)]
    assert db("SELECT COUNT(*) FROM processed_events") == [(0,)]


def test_unrelated_event_ignored(client, db) -> None:
    """AC-NOT-10, NOT-BR-01."""
    from insurance_shared.messaging import EventEnvelope

    envelope = EventEnvelope.create("document.uploaded", "document-service", {"claim_id": "clm-1"})
    assert client.app.state.notification_service.handle_event(envelope) is False
    assert db("SELECT COUNT(*) FROM processed_events") == [(0,)]


def test_no_pii_in_logs(deliver, caplog) -> None:
    """AC-NOT-14, NOT-BR-13: neither the email address nor the message body is logged (even on failure)."""
    caplog.set_level(logging.DEBUG)
    deliver("customer.registered")
    deliver("claim.status_changed", to_status="REJECTED", reason="Policy excludes racing")
    logged = " ".join(f"{record.getMessage()} {record.__dict__}" for record in caplog.records)
    assert "notification created" in logged
    assert EMAIL not in logged
    assert "Meera" not in logged and "Policy excludes racing" not in logged
