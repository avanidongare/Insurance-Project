# notification-service — Acceptance Criteria

| ID | Scenario | Rules |
|---|---|---|
| AC-NOT-01 | **Given** `customer.registered {customer_id, full_name, email}` **When** consumed **Then** a recipient with that email is stored, a `CUSTOMER_WELCOME` notification addressed to the customer is created, and deliveries are EMAIL `SENT` and IN_APP `SENT`. | NOT-BR-03, 05, 06 |
| AC-NOT-02 | **Given** any consumed event delivered twice (same `event_id`) **Then** exactly one notification and one set of deliveries exist and the email adapter was called once. | NOT-BR-02 |
| AC-NOT-03 | **Given** each policy event (`purchased`, `renewed`, `cancelled`, `expired`) **Then** the matching `POLICY_*` notification names the policy number; `policy.cancelled` includes the reason. | NOT-BR-04 |
| AC-NOT-04 | **Given** `claim.submitted` and `claim.status_changed {to_status: APPROVED}` **Then** `CLAIM_SUBMITTED` and `CLAIM_STATUS_CHANGED` notifications name the claim number and new status; SMS is `SKIPPED / no_contact`. | NOT-BR-04, 06 |
| AC-NOT-05 | **Given** a notification for a customer with no recipient record **Then** EMAIL is `SKIPPED / no_contact` and IN_APP is still `SENT`. | NOT-BR-06 |
| AC-NOT-06 | **Given** `customer.deactivated` **Then** the `ACCOUNT_DEACTIVATED` email is `SENT`; a later policy event for that customer has EMAIL `SKIPPED / recipient_inactive`. A deactivation consumed before registration leaves the recipient inactive after registration. | NOT-BR-05, 07 |
| AC-NOT-07 | **Given** the email adapter raises **Then** the EMAIL delivery is `FAILED` (`error = sender_error`), the notification and IN_APP delivery are stored, and the handler does not raise. | NOT-BR-08 |
| AC-NOT-08 | **Given** a known claim **When** `fraud.review_completed {outcome: CLEARED}` **Then** a `CLAIM_VERIFICATION_COMPLETED` in-app notification is created whose title and body do not contain "fraud"; with `CONFIRMED_FRAUD` no notification is created (event still marked processed). | NOT-BR-09 |
| AC-NOT-09 | **Given** `fraud.review_completed` for an unknown claim **Then** the handler raises (retry/DLQ) and nothing is stored or marked processed. | NOT-BR-10 |
| AC-NOT-10 | **Given** an unrelated event type (e.g. `document.uploaded`) **Then** it is ignored (handler returns false, nothing stored). | NOT-BR-01 |
| AC-NOT-11 | **Given** a customer with 3 in-app notifications and one email-only notification **When** `GET /api/v1/notifications` **Then** 3 items newest first with `total = 3`, `unread_count = 3`; `unread_only=true` filters; another customer's notifications are never listed. | NOT-BR-11 |
| AC-NOT-12 | **Given** an ADJUSTER, ADMIN or no token **When** calling either inbox endpoint **Then** `403` / `401` problem+json. | NOT-BR-11 |
| AC-NOT-13 | **Given** own unread notification **When** `POST …/{id}/read` **Then** `200`, `read: true`, `read_at` set, `unread_count` decreases; repeating keeps the original `read_at`. Another customer's id, an unknown id, or an email-only notification → `404 notification_not_found`. | NOT-BR-11, 12 |
| AC-NOT-14 | **Given** any notification is created **Then** no log record contains the recipient's email address or the message body. | NOT-BR-13, SEC-06 |
| AC-NOT-15 | **Given** customer-, policy- and claim-service wired to notification-service (in-memory broker) **When** a customer registers, buys a policy and submits a claim **Then** the customer's inbox shows welcome, policy and claim notifications. | FR-NOT-01, FR-NOT-02 |
| AC-NOT-16 | `GET /health` → 200; `GET /ready` → 200 when the database is reachable. | NFR-05 |
| AC-NOT-17 | **Given** a customer lists their notifications **When** the request completes **Then** an `access_audit_log` row records it; GET /access-log is ADMIN only. | NOT-BR-14, SEC-12 |
| AC-NOT-18 | **Given** any `/api/v1` request **When** it completes **Then** it carries the SEC-15 headers and `Cache-Control: no-store`. | NOT-BR-15, SEC-15 |
