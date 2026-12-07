# notification-service

Turns domain events into customer notifications (email / SMS / in-app) and serves the customer's inbox.

| | |
|---|---|
| Status | ✅ Complete (M6) |
| Port | 8006 |
| Specs | [`specs/`](specs/) — api-spec, business-rules, acceptance-criteria, test-scenarios, database-schema |
| Consumes | `customer.registered/updated/deactivated`, `policy.purchased/renewed/cancelled/expired`, `claim.submitted/status_changed`, `fraud.review_completed` |
| Publishes | nothing · makes no synchronous calls (AR-14) |
| Users | CUSTOMER only (own inbox); staff tokens get 403 |

## How it works

```
event ──▶ processed_events? ──yes──▶ ack, nothing sent (NOT-BR-02)
            │ no
            ▼
  update projections (recipients from customer.*, claim_refs from claim.*)
            ▼
  render template (deterministic, NOT-BR-04) ──▶ none for CONFIRMED_FRAUD (NOT-BR-09)
            ▼
  per channel: IN_APP → stored · EMAIL/SMS → sender, or SKIPPED (no_contact / recipient_inactive),
               or FAILED (sender_error) — the notification is never lost (NOT-BR-08)
```

| Template | Channels |
|---|---|
| CUSTOMER_WELCOME, PROFILE_UPDATED, POLICY_PURCHASED/RENEWED/CANCELLED | EMAIL, IN_APP |
| POLICY_EXPIRED, CLAIM_SUBMITTED, CLAIM_STATUS_CHANGED | EMAIL, SMS, IN_APP |
| ACCOUNT_DEACTIVATED | EMAIL |
| CLAIM_VERIFICATION_COMPLETED (fraud review CLEARED; neutral wording) | IN_APP |

Known v1 limits (in the spec): customer-service doesn't publish phone numbers, so SMS is always `SKIPPED / no_contact`.
Failed email/SMS deliveries aren't retried. Email and SMS go through the local `log` adapters only.

## Run locally

```bash
pip install -r requirements-dev.txt && pip install -e shared
PYTHONPATH=services/notification-service uvicorn notification_service.main:create_app --factory --port 8006
```

Or run the whole platform with `python scripts/run_local.py`. Events from the other services are routed to this
service in-process.

## Configuration

| Env var | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/notification.db` | |
| `EMAIL_BACKEND` / `SMS_BACKEND` | `log` | only `log` in v1 |
| `MESSAGING_BACKEND` / `RABBITMQ_URL` | `memory` | `rabbitmq` starts the consumer (queue `notification-service.events`) |
| `JWT_SECRET` / `JWT_ISSUER` / `JWT_AUDIENCE` | shared dev defaults | must match customer-service |
| `RATE_LIMIT_PER_MINUTE` / `AUTH_RATE_LIMIT_PER_MINUTE` / `AI_RATE_LIMIT_PER_MINUTE` / `MAX_REQUEST_BYTES` / `RATE_LIMIT_ENABLED` | 300 / 20 / 20 / 1 MiB / true | HTTP security guardrails (SEC-15) |

## Tests

```bash
pytest services/notification-service                              # unit + integration
pytest tests/integration/test_notification_end_to_end.py          # customer → policy → claim → inbox
pytest tests/api-contract/test_notification_contract.py
```

## Security notes
- Inbox is customer-only; another customer's notification returns 404, not 403 (SEC-04).
- Logs never contain the email address, phone number or message body. The local adapters log ids only (SEC-06).
- Fraud results never reach the customer: CONFIRMED_FRAUD sends nothing, and CLEARED uses neutral wording.
- Recipient email is stored as PII in `recipients`. A retention/erasure job is on the M7 roadmap.
