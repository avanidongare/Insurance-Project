"""Integration tests: correlation ids, structured PII-free logs, probes, outbox reliability (AC-CUS-20, 21)."""

import json
import logging

from insurance_shared.logging import JsonFormatter


def test_correlation_id_echoed_and_generated(client) -> None:
    """AC-CUS-20."""
    echoed = client.get("/health", headers={"X-Correlation-ID": "test-corr-12345"})
    assert echoed.headers["X-Correlation-ID"] == "test-corr-12345"
    generated = client.get("/health")
    assert len(generated.headers["X-Correlation-ID"]) == 36
    injected = client.get("/health", headers={"X-Correlation-ID": "bad\nvalue"})
    assert injected.headers["X-Correlation-ID"] != "bad\nvalue"


def test_problem_json_contains_correlation_id(client) -> None:
    response = client.get("/api/v1/customers/me", headers={"X-Correlation-ID": "corr-abcdef12"})
    assert response.json()["correlation_id"] == "corr-abcdef12"


def test_logs_are_json_and_pii_free(client, make_payload, caplog) -> None:
    """AC-CUS-20 / SEC-06: emails, phones and passwords never reach log output."""
    formatter = JsonFormatter("customer-service", "test")
    with caplog.at_level(logging.INFO):
        client.post("/api/v1/customers", json=make_payload(email="leak.check@example.com", phone="9811122233"))
        client.post("/api/v1/auth/token", json={"email": "leak.check@example.com", "password": "Wrong-pass-123"})
    lines = [formatter.format(record) for record in caplog.records]
    assert lines
    parsed = [json.loads(line) for line in lines]
    request_logs = [p for p in parsed if p["message"] == "request completed"]
    assert request_logs
    assert {"http_method", "path", "status_code", "duration_ms", "correlation_id", "service"} <= request_logs[0].keys()
    blob = "\n".join(lines)
    assert "leak.check@example.com" not in blob
    assert "9811122233" not in blob
    assert "Wrong-pass-123" not in blob


def test_probes(client) -> None:
    """AC-CUS-21."""
    assert client.get("/health").json() == {"status": "ok", "service": "customer-service"}
    assert client.get("/ready").status_code == 200


def test_outbox_retries_after_broker_failure(client, bus, make_payload) -> None:
    """NFR-06: a broker outage does not lose events or fail the request."""
    bus.fail_next = 1
    response = client.post("/api/v1/customers", json=make_payload(email="retry@example.com"))
    assert response.status_code == 201
    assert bus.of_type("customer.registered") == []
    assert client.app.state.outbox_relay.flush() == 1
    assert [e.data["customer_id"] for e in bus.of_type("customer.registered")] == [response.json()["id"]]


def test_unknown_route_is_problem_json(client) -> None:
    response = client.get("/api/v1/nope")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
