"""Deterministic message templates — the NOT-BR-04 table in specs/business-rules.md.

Templates read only the fields they need from event ``data``. They never include fraud scores, flags, reviewer
identities or adjuster notes (NOT-BR-04, NOT-BR-09).
"""

from collections.abc import Callable
from typing import Any

from insurance_shared.errors import ValidationFailed
from notification_service.domain.entities import Channel, Message, ReferenceType

EMAIL_INAPP = (Channel.EMAIL, Channel.IN_APP)
ALL_CHANNELS = (Channel.EMAIL, Channel.SMS, Channel.IN_APP)
MAX_REASON = 300

_STATUS_TEXT = {
    "IN_REVIEW": "An adjuster is now reviewing your claim.",
    "APPROVED": "Good news: your claim has been approved.",
    "REJECTED": "Your claim has been rejected.",
    "CLOSED": "Your claim has been closed.",
}


def _req(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None or str(value).strip() == "":
        raise ValidationFailed(f"event data is missing '{key}'")
    return str(value)


def _reason(data: dict[str, Any]) -> str:
    reason = str(data.get("reason") or "").strip()
    return reason[:MAX_REASON]


def _msg(
    data: dict[str, Any], template: str, title: str, body: str, channels: tuple[Channel, ...], ref: ReferenceType
) -> Message:
    key = {ReferenceType.CUSTOMER: "customer_id", ReferenceType.POLICY: "policy_id", ReferenceType.CLAIM: "claim_id"}
    return Message(_req(data, "customer_id"), template, title[:200], body[:1000], channels, ref, _req(data, key[ref]))


def _welcome(d: dict[str, Any]) -> Message:
    body = (
        f"Hi {_req(d, 'full_name')}, your SureClaim account is ready. You can now buy motor policies, "
        "submit claims and track them here."
    )
    return _msg(d, "CUSTOMER_WELCOME", "Welcome to SureClaim", body, EMAIL_INAPP, ReferenceType.CUSTOMER)


def _profile_updated(d: dict[str, Any]) -> Message:
    fields = d.get("changed_fields") or []
    if not isinstance(fields, list):
        raise ValidationFailed("event data 'changed_fields' must be a list")
    changed = ", ".join(str(f).replace("_", " ") for f in fields) or "your profile"
    body = f"These details were changed: {changed}. If you did not make this change, contact support immediately."
    return _msg(d, "PROFILE_UPDATED", "Your profile was updated", body, EMAIL_INAPP, ReferenceType.CUSTOMER)


def _deactivated(d: dict[str, Any]) -> Message:
    body = "Your SureClaim account has been deactivated. Contact support if you believe this is a mistake."
    return _msg(
        d, "ACCOUNT_DEACTIVATED", "Your account has been deactivated", body, (Channel.EMAIL,), ReferenceType.CUSTOMER
    )


def _policy_purchased(d: dict[str, Any]) -> Message:
    number = _req(d, "policy_number")
    body = f"Policy {number} is active from {_req(d, 'start_date')} to {_req(d, 'end_date')}."
    return _msg(d, "POLICY_PURCHASED", f"Policy {number} is active", body, EMAIL_INAPP, ReferenceType.POLICY)


def _policy_renewed(d: dict[str, Any]) -> Message:
    number = _req(d, "policy_number")
    body = f"Policy {number} has been renewed and now runs until {_req(d, 'new_end_date')}."
    return _msg(d, "POLICY_RENEWED", f"Policy {number} renewed", body, EMAIL_INAPP, ReferenceType.POLICY)


def _policy_cancelled(d: dict[str, Any]) -> Message:
    number = _req(d, "policy_number")
    reason = _reason(d)
    body = f"Policy {number} has been cancelled." + (f" Reason: {reason}" if reason else "")
    return _msg(d, "POLICY_CANCELLED", f"Policy {number} cancelled", body, EMAIL_INAPP, ReferenceType.POLICY)


def _policy_expired(d: dict[str, Any]) -> Message:
    number = _req(d, "policy_number")
    body = (
        f"Policy {number} expired on {_req(d, 'end_date')}. Your vehicle is no longer covered; "
        "renew within the 90-day grace period to keep your history."
    )
    return _msg(d, "POLICY_EXPIRED", f"Policy {number} has expired", body, ALL_CHANNELS, ReferenceType.POLICY)


def _claim_submitted(d: dict[str, Any]) -> Message:
    number = _req(d, "claim_number")
    body = f"We have received claim {number}. We will let you know as soon as an adjuster picks it up."
    return _msg(d, "CLAIM_SUBMITTED", f"Claim {number} received", body, ALL_CHANNELS, ReferenceType.CLAIM)


def _claim_status_changed(d: dict[str, Any]) -> Message:
    number, status = _req(d, "claim_number"), _req(d, "to_status")
    body = _STATUS_TEXT.get(status, f"Your claim is now {status}.")
    reason = _reason(d)
    if status == "REJECTED" and reason:
        body += f" Reason: {reason}"
    title = f"Claim {number} is now {status.replace('_', ' ')}"
    return _msg(d, "CLAIM_STATUS_CHANGED", title, f"Claim {number}: {body}", ALL_CHANNELS, ReferenceType.CLAIM)


def _review_completed(d: dict[str, Any]) -> Message | None:
    """NOT-BR-09: neutral wording on CLEARED; nothing on CONFIRMED_FRAUD."""
    if _req(d, "outcome") != "CLEARED":
        return None
    number = _req(d, "claim_number")
    body = f"An additional verification step on claim {number} is complete and it is back with your adjuster."
    return _msg(
        d,
        "CLAIM_VERIFICATION_COMPLETED",
        f"Claim {number} verification complete",
        body,
        (Channel.IN_APP,),
        ReferenceType.CLAIM,
    )


TEMPLATES: dict[str, Callable[[dict[str, Any]], Message | None]] = {
    "customer.registered": _welcome,
    "customer.updated": _profile_updated,
    "customer.deactivated": _deactivated,
    "policy.purchased": _policy_purchased,
    "policy.renewed": _policy_renewed,
    "policy.cancelled": _policy_cancelled,
    "policy.expired": _policy_expired,
    "claim.submitted": _claim_submitted,
    "claim.status_changed": _claim_status_changed,
    "fraud.review_completed": _review_completed,
}


def render(event_type: str, data: dict[str, Any]) -> Message | None:
    """Render the message for an event, or None when the event must not notify the customer."""
    template = TEMPLATES.get(event_type)
    if template is None:
        raise ValidationFailed(f"no template for event type '{event_type}'")
    return template(data)
