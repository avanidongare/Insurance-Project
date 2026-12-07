# policy-service — API Specification

| Spec version | Date | Change |
|---|---|---|
| 1.4 | 2026-12-07 | `POST /api/v1/assistant/chat` — policy assistant chatbot (POL-BR-30…35) |
| 1.3 | 2026-12-03 | `403 kyc_required` / `503 customer_service_unavailable` on purchase and renew (POL-BR-27); §12 access log |
| 1.2 | 2026-12-02 | `503 wording_unavailable` on the wording search (POL-BR-26) |
| 1.1 | 2026-12-02 | `POST /internal/policy-wordings/search` — clause retrieval for the coverage check (POL-BR-21…24) |
| 1.0 | 2026-12-01 | Initial |

Base URL (local): `http://localhost:8002`. Conventions and RFC 7807 errors as in `skill.md` §5. Authentication uses
JWTs issued by customer-service (same `JWT_SECRET` / `JWT_ISSUER` / `JWT_AUDIENCE`). Money fields are strings with
2 decimals.

## Schemas

**VehicleIn / VehicleOut**

| Field | Type | Constraints (POL-BR-03) |
|---|---|---|
| `registration_number` | string | normalised, `^[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}$` |
| `vehicle_type` | `PRIVATE_CAR` \| `TWO_WHEELER` | |
| `make`, `model` | string | 1–50 |
| `manufacture_year` | int | 1980 … current year |
| `engine_cc` | int | 50 … 8000 |

**PremiumOut** — `tp_premium, od_premium, net_premium, gst, total_premium` (money strings).

**QuoteResponse** — `id, policy_type, vehicle, idv (money | null), sum_insured, premium, valid_until (datetime), created_at`.

**PolicyResponse**

| Field | Type |
|---|---|
| `id`, `policy_number`, `customer_id`, `quote_id` | string |
| `policy_type` | `COMPREHENSIVE` \| `THIRD_PARTY` |
| `status` | `ACTIVE` \| `EXPIRED` \| `CANCELLED` |
| `vehicle` | VehicleOut |
| `idv` | money \| null |
| `sum_insured` | money |
| `premium` | PremiumOut (current term) |
| `inception_date`, `start_date`, `end_date` | date |
| `term_number` | int |
| `cancelled_at` | datetime \| null |
| `cancellation_reason` | string \| null |
| `created_at`, `updated_at` | datetime |

---

## 1. Create quote — `POST /api/v1/quotes` (CUSTOMER)

Request `{ "policy_type": "COMPREHENSIVE" | "THIRD_PARTY", "vehicle": VehicleIn, "idv": money | null }`

| Status | Body / `type` |
|---|---|
| 201 | QuoteResponse |
| 403 | `forbidden` (non-customer) / `customer_deactivated` |
| 422 | `validation_error` / `vehicle_too_old_for_comprehensive` |

## 2. Purchase policy — `POST /api/v1/policies` (CUSTOMER)

Request `{ "quote_id": string, "start_date": date | null }`

| Status | Body / `type` |
|---|---|
| 201 | PolicyResponse, `Location: /api/v1/policies/{id}` |
| 403 | `customer_deactivated` / `kyc_required` (POL-BR-27) |
| 404 | `quote_not_found` |
| 409 | `quote_already_used` / `vehicle_already_insured` |
| 422 | `quote_expired` / `invalid_start_date` / `validation_error` |
| 503 | `customer_service_unavailable` (POL-BR-27) |

Side effect: `policy.purchased`.

## 3. List policies — `GET /api/v1/policies?status=&customer_id=&limit=20&offset=0` (CUSTOMER, ADJUSTER, ADMIN)

CUSTOMER sees own policies only (`customer_id` filter ignored). ADJUSTER/ADMIN see all, optionally filtered.
Ordered by `created_at` desc.

| Status | Body / `type` |
|---|---|
| 200 | `{items: PolicyResponse[], total, limit, offset}` |
| 422 | `validation_error` |

## 4. Get policy — `GET /api/v1/policies/{policy_id}` (owner, ADJUSTER, ADMIN)

| Status | Body / `type` |
|---|---|
| 200 | PolicyResponse |
| 404 | `policy_not_found` (also for other customers' policies) |

## 5. Policy history — `GET /api/v1/policies/{policy_id}/history` (owner, ADJUSTER, ADMIN)

| Status | Body / `type` |
|---|---|
| 200 | `[{action, from_status, to_status, actor_id, reason, occurred_at}]` oldest first |
| 404 | `policy_not_found` |

## 6. Renew — `POST /api/v1/policies/{policy_id}/renew` (owner CUSTOMER)

No body.

| Status | Body / `type` |
|---|---|
| 200 | PolicyResponse (new term) |
| 403 | `customer_deactivated` / `kyc_required` (POL-BR-27) |
| 503 | `customer_service_unavailable` (POL-BR-27) |
| 404 | `policy_not_found` |
| 409 | `policy_cancelled_cannot_renew` (BR-03) / `vehicle_already_insured` / `concurrent_modification` |
| 422 | `renewal_window_not_open` / `renewal_grace_period_elapsed` / `vehicle_too_old_for_comprehensive` |

Side effect: `policy.renewed`.

## 7. Cancel — `POST /api/v1/policies/{policy_id}/cancel` (owner CUSTOMER, ADMIN)

Request `{ "reason": string 5–500 }`

| Status | Body / `type` |
|---|---|
| 200 | PolicyResponse (`status: CANCELLED`) |
| 404 | `policy_not_found` |
| 409 | `policy_already_cancelled` / `invalid_state_transition` / `concurrent_modification` |
| 422 | `validation_error` |

Side effect: `policy.cancelled`.

## 8. Internal policy lookup — `GET /internal/policies/{policy_id}` (SYSTEM)

| Status | Body / `type` |
|---|---|
| 200 | `{id, policy_number, customer_id, status, policy_type, start_date, end_date, sum_insured, vehicle_registration}` |
| 403 | `forbidden` |
| 404 | `policy_not_found` |

## 9. Expiry sweep — `POST /internal/jobs/expire-policies` (SYSTEM, ADMIN)

| Status | Body / `type` |
|---|---|
| 200 | `{ "expired": int }` |
| 403 | `forbidden` |

## 10. Policy wording search — `POST /internal/policy-wordings/search` (SYSTEM)

Retrieval step of claim-service's coverage check (POL-BR-22). Read-only; no state change.

Request:

| Field | Type | Constraints |
|---|---|---|
| `policy_type` | `COMPREHENSIVE` \| `THIRD_PARTY` | required |
| `query` | string | 1–5000 chars (claim narrative; never logged — POL-BR-23) |
| `category` | claim category \| null | `COLLISION`, `THEFT`, `FIRE`, `NATURAL_CALAMITY`, `VANDALISM`, `GLASS_DAMAGE`, `THIRD_PARTY_LIABILITY`, `OTHER` |
| `k` | int | 1–12, default 6 |

| Status | Body / `type` |
|---|---|
| 200 | `{policy_type, wording_version, passages: [{clause_id, section, title, text, categories[], triggers[], excludes_categories[], score}]}` (score: float, highest first; may be empty) |
| 403 | `forbidden` (any non-SYSTEM token) |
| 422 | `validation_error` |
| 503 | `wording_unavailable` — wording source not loaded yet, or no wording for that policy type (POL-BR-26) |

## 13. Policy assistant chat — `POST /api/v1/assistant/chat` (CUSTOMER, ADJUSTER, ADMIN)

Retrieval-augmented answer to a question about the policy wording (POL-BR-30…34). Stateless: the client sends the
recent turns back in `history`. Read-only; nothing is stored. Rate limited by the `ai` bucket (POL-BR-35).

Request (exactly one of `policy_id` / `policy_type`):

| Field | Type | Constraints |
|---|---|---|
| `question` | string | 3–500 chars, trimmed (never logged — POL-BR-34) |
| `policy_id` | string \| null | a policy the caller may read (POL-BR-15) |
| `policy_type` | `COMPREHENSIVE` \| `THIRD_PARTY` \| null | |
| `history` | `[{role: "user" \| "assistant", content: string 1–1000}]` | 0–6 items, oldest first |

| Status | Body / `type` |
|---|---|
| 200 | `{answer, answered: bool, citations: [{clause_id, section, title, excerpt}], policy_type, policy_id \| null, wording_version, ai_backend, prompt_version, disclaimer}` |
| 403 | `forbidden` (SYSTEM token) |
| 404 | `policy_not_found` (unknown, or another customer's policy) |
| 422 | `validation_error` (bad question / history, neither or both scopes) |
| 503 | `wording_unavailable` (POL-BR-26) / `assistant_disabled` (POL-BR-35) |

`citations[].excerpt` is the clause text cut to 300 chars at a word boundary. `answered = false` means the wording
does not address the question; `citations` is then empty.

## 12. Access log — `GET /api/v1/access-log` (ADMIN)
SEC-12 audit trail of this service, newest first. Query: `actor_id`, `resource_id`, `action`
(`read`|`create`|`update`|`delete`|`ai_input`), `since` (datetime), `limit` (1–200, default 50), `offset`.

| Status | Body / `type` |
|---|---|
| 200 | `{items: [{id, occurred_at, actor_id, actor_role, action, method, route, resource_type, resource_id, status_code, outcome, detail, correlation_id}], total, limit, offset}` |
| 401 | `not_authenticated` / `invalid_token` |
| 403 | `forbidden` (non-ADMIN) |
| 422 | `validation_error` |

## 11. Probes 🔓
`GET /health` → `200 {"status": "ok", "service": "policy-service"}` · `GET /ready` → 200 / 503.

## Consumed events
| Event | Effect |
|---|---|
| `customer.deactivated` | Record customer as deactivated (POL-BR-08); idempotent on `event_id` (POL-BR-19). |

## Outbound dependencies
| Dependency | Use | Failure |
|---|---|---|
| customer-service `GET /internal/customers/{id}` (SYSTEM token) | KYC status before purchase / renew (POL-BR-27) | `503 customer_service_unavailable` |

## Common auth errors
`401 not_authenticated`, `401 invalid_token`, `403 forbidden` — as customer-service.

## Security guardrails (SEC-15)

Every endpoint can also answer `413 payload_too_large`, `415 unsupported_media_type` or `429 rate_limited` (with `Retry-After`), as problem+json, before the endpoint runs. Rate-limited routes: `POST /api/v1/assistant/chat` uses the `ai` bucket (POL-BR-35); no `auth` routes. Responses carry the SEC-15 security headers.
