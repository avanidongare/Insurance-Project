"""Unit tests for structured logging & PII redaction (skill.md §10, SEC-06)."""

import json
import logging

from insurance_shared.logging import JsonFormatter, correlation_id_var, redact


def _format(message: str, **extra: object) -> dict:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, message, None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return json.loads(JsonFormatter("svc", "test").format(record))


def test_mandatory_fields_present() -> None:
    token = correlation_id_var.set("corr-12345678")
    try:
        entry = _format("hello")
    finally:
        correlation_id_var.reset(token)
    assert {"timestamp", "level", "service", "logger", "message", "correlation_id", "environment"} <= entry.keys()
    assert entry["correlation_id"] == "corr-12345678"


def test_sensitive_keys_and_free_text_are_redacted() -> None:
    entry = _format(
        "login for asha@example.com from +91 98765-43210 with Bearer abc.def.ghi",
        password="Secret-123",
        email="a@b.com",
        payload={"phone": "9876543210", "nested": {"access_token": "t"}},
        claim_id="c-1",
    )
    blob = json.dumps(entry)
    for leaked in ("asha@example.com", "98765-43210", "abc.def.ghi", "Secret-123", "a@b.com", "9876543210"):
        assert leaked not in blob
    assert entry["claim_id"] == "c-1"
    assert entry["password"] == "***"


def test_redact_leaves_amounts_and_ids_untouched() -> None:
    assert redact({"amount": "55000.00", "policy_id": "123e4567"}) == {"amount": "55000.00", "policy_id": "123e4567"}
