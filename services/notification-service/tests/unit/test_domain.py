"""Unit tests: templates, channel decisions, read state (no I/O)."""

from datetime import UTC, datetime

import pytest

from insurance_shared.errors import ValidationFailed
from notification_service.domain.entities import (
    NO_CONTACT,
    RECIPIENT_INACTIVE,
    Channel,
    Notification,
    Recipient,
    ReferenceType,
    skip_reason,
)
from notification_service.domain.templates import TEMPLATES, render

NOW = datetime(2026, 12, 2, 6, 0, tzinfo=UTC)

EXPECTED = {
    "customer.registered": ("CUSTOMER_WELCOME", {Channel.EMAIL, Channel.IN_APP}, ReferenceType.CUSTOMER),
    "customer.updated": ("PROFILE_UPDATED", {Channel.EMAIL, Channel.IN_APP}, ReferenceType.CUSTOMER),
    "customer.deactivated": ("ACCOUNT_DEACTIVATED", {Channel.EMAIL}, ReferenceType.CUSTOMER),
    "policy.purchased": ("POLICY_PURCHASED", {Channel.EMAIL, Channel.IN_APP}, ReferenceType.POLICY),
    "policy.renewed": ("POLICY_RENEWED", {Channel.EMAIL, Channel.IN_APP}, ReferenceType.POLICY),
    "policy.cancelled": ("POLICY_CANCELLED", {Channel.EMAIL, Channel.IN_APP}, ReferenceType.POLICY),
    "policy.expired": ("POLICY_EXPIRED", set(Channel), ReferenceType.POLICY),
    "claim.submitted": ("CLAIM_SUBMITTED", set(Channel), ReferenceType.CLAIM),
    "claim.status_changed": ("CLAIM_STATUS_CHANGED", set(Channel), ReferenceType.CLAIM),
    "fraud.review_completed": ("CLAIM_VERIFICATION_COMPLETED", {Channel.IN_APP}, ReferenceType.CLAIM),
}


def test_every_consumed_event_has_an_expected_template() -> None:
    """NOT-BR-01."""
    assert set(TEMPLATES) == set(EXPECTED)


@pytest.mark.parametrize("event_type", sorted(EXPECTED))
def test_templates(event_type: str, render_data: dict) -> None:
    """AC-NOT-03, AC-NOT-04, AC-NOT-08: template, channels, reference; no fraud wording or internals."""
    message = render(event_type, render_data[event_type])
    assert message is not None
    template, channels, ref_type = EXPECTED[event_type]
    assert (message.template, set(message.channels), message.reference_type) == (template, channels, ref_type)
    assert message.customer_id == "cust-1"
    text = f"{message.title} {message.body}".lower()
    assert "fraud" not in text and "adj-1" not in text and "risk" not in text
    assert 0 < len(message.title) <= 200 and 0 < len(message.body) <= 1000


def test_template_content(render_data: dict) -> None:
    """AC-NOT-03, AC-NOT-04."""
    assert "POL-2026-00000001" in render("policy.purchased", render_data["policy.purchased"]).title  # type: ignore[union-attr]
    assert "Vehicle sold" in render("policy.cancelled", render_data["policy.cancelled"]).body  # type: ignore[union-attr]
    approved = render("claim.status_changed", render_data["claim.status_changed"])
    assert approved is not None
    assert approved.title == "Claim CLM-2026-0000AB12 is now APPROVED"
    assert "Documents verified" not in approved.body  # reason only shown on rejection
    rejected = render("claim.status_changed", render_data["claim.status_changed"] | {"to_status": "REJECTED"})
    assert rejected is not None and "Documents verified" in rejected.body
    assert "Meera Iyer" in render("customer.registered", render_data["customer.registered"]).body  # type: ignore[union-attr]
    assert "full name, phone" in render("customer.updated", render_data["customer.updated"]).body  # type: ignore[union-attr]


def test_confirmed_fraud_renders_nothing(render_data: dict) -> None:
    """AC-NOT-08, NOT-BR-09."""
    confirmed = render_data["fraud.review_completed"] | {"outcome": "CONFIRMED_FRAUD"}
    assert render("fraud.review_completed", confirmed) is None


@pytest.mark.parametrize(
    ("event_type", "data"),
    [
        ("customer.registered", {"customer_id": "c", "email": "x@example.com"}),
        ("policy.purchased", {"customer_id": "c", "policy_id": "p"}),
        ("claim.status_changed", {"claim_id": "k", "claim_number": "CLM-1", "to_status": "APPROVED"}),
        ("customer.updated", {"customer_id": "c", "changed_fields": "phone"}),
        ("document.uploaded", {"customer_id": "c"}),
    ],
)
def test_render_rejects_bad_payload(event_type: str, data: dict) -> None:
    """NOT-BR-03: a malformed event raises (retry/DLQ) instead of producing a broken message."""
    with pytest.raises(ValidationFailed):
        render(event_type, data)


def test_channel_decision() -> None:
    """AC-NOT-05, AC-NOT-06, NOT-BR-06."""
    active = Recipient("c", NOW, NOW, email="a@example.com")
    assert skip_reason(Channel.IN_APP, None) is None
    assert skip_reason(Channel.EMAIL, None) == NO_CONTACT
    assert skip_reason(Channel.EMAIL, active) is None
    assert skip_reason(Channel.SMS, active) == NO_CONTACT
    active.deactivate(NOW)
    assert skip_reason(Channel.EMAIL, active) == RECIPIENT_INACTIVE


def test_registration_never_reactivates() -> None:
    """NOT-BR-05: out-of-order deactivation then registration stays inactive."""
    recipient = Recipient("c", NOW, NOW)
    recipient.deactivate(NOW)
    recipient.register("a@example.com", NOW)
    assert recipient.email == "a@example.com" and recipient.active is False


def test_mark_read_idempotent(render_data: dict) -> None:
    """AC-NOT-13, NOT-BR-12."""
    message = render("claim.submitted", render_data["claim.submitted"])
    assert message is not None
    n = Notification.from_message("n-1", message, "evt-1", "claim.submitted", NOW, NOW)
    assert n.in_app and not n.is_read
    later = datetime(2026, 12, 3, tzinfo=UTC)
    assert n.mark_read(later) is True
    assert n.mark_read(datetime(2026, 12, 4, tzinfo=UTC)) is False
    assert n.read_at == later
