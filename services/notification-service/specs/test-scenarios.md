# notification-service — Test Scenarios

U = unit, I = integration (TestClient + temp SQLite), E = cross-service (`tests/integration`).

| # | Scenario | Type | AC / Rule | Test |
|---|---|---|---|---|
| 1 | Every consumed event type renders its template, channels and reference; no fraud wording | U | AC-NOT-03, 04, 08 | `test_domain.py::test_templates` |
| 2 | Missing/invalid event fields rejected | U | NOT-BR-03 | `test_domain.py::test_render_rejects_bad_payload` |
| 3 | Channel decision: no_contact, recipient_inactive, SENT | U | AC-NOT-05, 06 | `test_domain.py::test_channel_decision` |
| 4 | Mark read is idempotent | U | AC-NOT-13 | `test_domain.py::test_mark_read_idempotent` |
| 5 | Welcome notification + deliveries | I | AC-NOT-01 | `test_events.py::test_registration_creates_welcome` |
| 6 | Redelivery is a no-op | I | AC-NOT-02 | `test_events.py::test_redelivery_is_idempotent` |
| 7 | Policy and claim notifications | I | AC-NOT-03, 04 | `test_events.py::test_policy_and_claim_events` |
| 8 | Unknown recipient → email skipped | I | AC-NOT-05 | `test_events.py::test_unknown_recipient_skips_email` |
| 9 | Deactivation ordering | I | AC-NOT-06 | `test_events.py::test_deactivation` |
| 10 | Sender failure recorded, not raised | I | AC-NOT-07 | `test_events.py::test_sender_failure_is_recorded` |
| 11 | Fraud review cleared / confirmed / unknown claim | I | AC-NOT-08, 09 | `test_events.py::test_fraud_review_*` |
| 12 | Unrelated event ignored | I | AC-NOT-10 | `test_events.py::test_unrelated_event_ignored` |
| 13 | No PII in logs | I | AC-NOT-14 | `test_events.py::test_no_pii_in_logs` |
| 14 | Inbox list, filters, isolation | I | AC-NOT-11 | `test_api_inbox.py::test_list_inbox` |
| 15 | Role checks | I | AC-NOT-12 | `test_api_inbox.py::test_inbox_requires_customer` |
| 16 | Mark read flow and 404s | I | AC-NOT-13 | `test_api_inbox.py::test_mark_read` |
| 17 | Probes | I | AC-NOT-16 | `test_api_inbox.py::test_probes` |
| 18 | Register → buy policy → submit claim → inbox | E | AC-NOT-15 | `tests/integration/test_notification_end_to_end.py` |
| 19 | OpenAPI ⇔ api-spec.md | contract | AR-09 | `tests/api-contract/test_notification_contract.py` |
| 20 | Reads audited; ADMIN-only access log | I | AC-NOT-17 | `test_access_audit.py` |
