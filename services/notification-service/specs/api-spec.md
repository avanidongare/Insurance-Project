# notification-service — API Specification

| Spec version | Date | Change |
|---|---|---|
| 1.1 | 2026-12-03 | §4 access log (NOT-BR-14) |
| 1.0 | 2026-12-02 | Initial |

Base URL (local): `http://localhost:8006`. Conventions and RFC 7807 errors: `skill.md` §5. **Inbox endpoints
require a CUSTOMER token** (ADJUSTER / ADMIN / SYSTEM → `403 forbidden`, NOT-BR-11).

## Schemas

**NotificationResponse**

| Field | Type |
|---|---|
| `id` | UUID string |
| `event_type` | string (the consumed event, e.g. `claim.status_changed`) |
| `template` | string (NOT-BR-04 table) |
| `title` | string ≤ 200 |
| `body` | string ≤ 1000 |
| `reference_type` | `CUSTOMER` \| `POLICY` \| `CLAIM` |
| `reference_id` | string (customer, policy or claim id) |
| `read` | bool |
| `read_at` | datetime \| null |
| `created_at` | datetime |

---

## 1. List own notifications — `GET /api/v1/notifications?unread_only=false&limit=20&offset=0`
In-app notifications of the caller, newest first (NOT-BR-11).

`200 {items: NotificationResponse[], total, limit, offset, unread_count}` · `401` · `403 forbidden` · `422`.

`total` counts the filtered list; `unread_count` always counts all unread in-app notifications of the caller.

## 2. Mark as read — `POST /api/v1/notifications/{notification_id}/read`
No body. Idempotent (NOT-BR-12).

| Status | Body / `type` |
|---|---|
| 200 | NotificationResponse (`read: true`) |
| 401 | `unauthorized` |
| 403 | `forbidden` (non-customer token) |
| 404 | `notification_not_found` (unknown, another customer's, or not an in-app notification) |

## 4. Access log — `GET /api/v1/access-log` (ADMIN)
SEC-12 audit trail of this service, newest first. Query: `actor_id`, `resource_id`, `action`
(`read`|`create`|`update`|`delete`|`ai_input`), `since` (datetime), `limit` (1–200, default 50), `offset`.

| Status | Body / `type` |
|---|---|
| 200 | `{items: [{id, occurred_at, actor_id, actor_role, action, method, route, resource_type, resource_id, status_code, outcome, detail, correlation_id}], total, limit, offset}` |
| 401 | `not_authenticated` / `invalid_token` |
| 403 | `forbidden` (non-ADMIN) |
| 422 | `validation_error` |

## 3. Probes 🔓
`GET /health` → `200 {"status": "ok", "service": "notification-service"}` · `GET /ready` → 200 / 503.

## Consumed events (queue `notification-service.events`)
| Event | Effect |
|---|---|
| `customer.registered` | Recipient stored (email); `CUSTOMER_WELCOME` |
| `customer.updated` | `PROFILE_UPDATED` |
| `customer.deactivated` | `ACCOUNT_DEACTIVATED`, then recipient inactive (NOT-BR-07) |
| `policy.purchased` / `renewed` / `cancelled` / `expired` | `POLICY_*` |
| `claim.submitted` | Claim reference stored; `CLAIM_SUBMITTED` |
| `claim.status_changed` | Claim reference upserted; `CLAIM_STATUS_CHANGED` |
| `fraud.review_completed` | `CLEARED` → `CLAIM_VERIFICATION_COMPLETED`; `CONFIRMED_FRAUD` → nothing (NOT-BR-09) |

## Published events
None.

## Security guardrails (SEC-15)

Every endpoint can also answer `413 payload_too_large`, `415 unsupported_media_type` or `429 rate_limited` (with `Retry-After`), as problem+json, before the endpoint runs. Rate-limited routes: no `auth` or `ai` routes (default limit only). Responses carry the SEC-15 security headers.
