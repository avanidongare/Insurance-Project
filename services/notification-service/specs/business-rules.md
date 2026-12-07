# notification-service — Business Rules

| Spec version | Date | Change |
|---|---|---|
| 1.2 | 2026-12-03 | HTTP security guardrails: headers, body-size and media-type checks, rate limits (NOT-BR-15, SEC-15) |
| 1.1 | 2026-12-03 | Access audit (NOT-BR-14, SEC-12) |
| 1.0 | 2026-12-02 | Initial specification (FR-NOT-01, FR-NOT-02) |

Platform rules referenced: SEC-04, SEC-06, NFR-06, NFR-08, AR-07, AR-13, AR-14. Business KPI: customer notification
latency < 60 s after a state change (`context/business-context.md`).

## Concepts
- **Notification** — one message to one customer, created from one consumed domain event. Rendered once from a
  deterministic template; never edited afterwards.
- **Channel** — `EMAIL`, `SMS` or `IN_APP`. Each template declares its channels.
- **Delivery** — the outcome of one channel for one notification (`SENT`, `SKIPPED`, `FAILED`), kept for audit.
- **Recipient** — local projection of a customer's contact data and status, built from `customer.*` events.
- **Claim reference** — local projection `claim_id → customer_id, claim_number`, built from `claim.*` events
  (needed because `fraud.review_completed` carries no `customer_id`).

## Rules

| ID | Rule | Trace |
|---|---|---|
| NOT-BR-01 | The service consumes `customer.registered`, `customer.updated`, `customer.deactivated`, `policy.purchased`, `policy.renewed`, `policy.cancelled`, `policy.expired`, `claim.submitted`, `claim.status_changed` and `fraud.review_completed`. Every other event type is ignored. It publishes nothing and makes **no synchronous calls** to other services. | FR-NOT-01, AR-14 |
| NOT-BR-02 | **Idempotency:** each `event_id` is processed at most once (`processed_events`). A redelivered event creates no second notification and sends nothing again. | AR-07, NFR-06 |
| NOT-BR-03 | **One event → at most one notification** for the customer named in the event (`data.customer_id`, or the claim reference for `fraud.review_completed`). The notification records `source_event_id` (unique), `event_type`, `template` and the event's `occurred_at`. | FR-NOT-01, NFR-08 |
| NOT-BR-04 | **Templates and channels** (see table below) are deterministic code, not configuration or AI. Message text contains only the customer's name, business numbers (policy/claim number), dates and statuses — never amounts tied to fraud, risk scores, flags, reviewer identities, adjuster notes or free text from the event other than the cancellation/transition reason. | SEC-06 |
| NOT-BR-05 | **Recipient directory:** `customer.registered` stores the customer's email (email is immutable, FR-CUS-03). `customer.deactivated` marks the recipient inactive. Out-of-order delivery is tolerated: a deactivation seen before registration creates an inactive recipient, and a later registration fills the email but keeps it inactive. | FR-NOT-01 |
| NOT-BR-06 | **Channel delivery:** `IN_APP` is delivered by storing the notification (`SENT`). `EMAIL` is sent only when the recipient has an email and is active; `SMS` only when a phone number is known and the recipient is active. Otherwise the delivery is `SKIPPED` with reason `no_contact` or `recipient_inactive`. v1 events carry no phone number, so SMS is always `SKIPPED / no_contact` until customer-service publishes one. | FR-NOT-01 |
| NOT-BR-07 | **Deactivation notice:** the `ACCOUNT_DEACTIVATED` email is sent *before* the recipient is marked inactive, so the customer is told their account was closed; nothing is sent by email/SMS afterwards. | FR-NOT-01 |
| NOT-BR-08 | **Sender failure never loses the notification:** if an email/SMS adapter raises, that delivery is recorded `FAILED` with an error code and the notification (and its in-app copy) is still stored. Failed deliveries are not retried automatically in v1 (roadmap). | NFR-06 |
| NOT-BR-09 | **Fraud confidentiality:** `fraud.review_completed` with outcome `CLEARED` produces a neutral `CLAIM_VERIFICATION_COMPLETED` message that does not mention fraud. Outcome `CONFIRMED_FRAUD` produces **no** customer notification (the customer learns the result through the claim's `REJECTED` status change). | fraud-service FRD-BR-08 |
| NOT-BR-10 | **Claim references:** `claim.submitted` and `claim.status_changed` upsert the claim reference. A `fraud.review_completed` for an unknown claim raises so the broker retries it (then DLQ); it is not silently dropped. | NFR-06, AR-07 |
| NOT-BR-11 | **Inbox access:** only `CUSTOMER` tokens may use the inbox API; ADJUSTER/ADMIN/SYSTEM get `403`. A customer sees only their own notifications that include the `IN_APP` channel, newest first; another customer's notification is `404` (IDOR). | FR-NOT-02, SEC-04, AR-13 |
| NOT-BR-12 | **Mark read** sets `read_at` once; marking an already-read notification is idempotent (`200`, `read_at` unchanged). | FR-NOT-02 |
| NOT-BR-14 | **Access audit** per SEC-12 (`access_audit_log`, `GET /api/v1/access-log` for ADMIN). | SEC-12 |
| NOT-BR-13 | **Logging:** notification and delivery logs include ids, event type, template, channel and status only — never the email address, phone number or message body. The local email/SMS adapters log the same fields (they do not send real messages). | SEC-06, NFR-05 |
| NOT-BR-15 | **HTTP security guardrails** per SEC-15. Routes: no `auth` or `ai` routes (default limit only). Over a limit → `429 rate_limited` with `Retry-After`; oversized body → `413 payload_too_large`; wrong media type → `415 unsupported_media_type`. | SEC-15 |

## Templates

| Event | Template | Channels | Title |
|---|---|---|---|
| `customer.registered` | `CUSTOMER_WELCOME` | EMAIL, IN_APP | Welcome to SureClaim |
| `customer.updated` | `PROFILE_UPDATED` | EMAIL, IN_APP | Your profile was updated |
| `customer.deactivated` | `ACCOUNT_DEACTIVATED` | EMAIL | Your account has been deactivated |
| `policy.purchased` | `POLICY_PURCHASED` | EMAIL, IN_APP | Policy {policy_number} is active |
| `policy.renewed` | `POLICY_RENEWED` | EMAIL, IN_APP | Policy {policy_number} renewed |
| `policy.cancelled` | `POLICY_CANCELLED` | EMAIL, IN_APP | Policy {policy_number} cancelled |
| `policy.expired` | `POLICY_EXPIRED` | EMAIL, SMS, IN_APP | Policy {policy_number} has expired |
| `claim.submitted` | `CLAIM_SUBMITTED` | EMAIL, SMS, IN_APP | Claim {claim_number} received |
| `claim.status_changed` | `CLAIM_STATUS_CHANGED` | EMAIL, SMS, IN_APP | Claim {claim_number} is now {to_status} |
| `fraud.review_completed` (CLEARED) | `CLAIM_VERIFICATION_COMPLETED` | IN_APP | Claim {claim_number} verification complete |
