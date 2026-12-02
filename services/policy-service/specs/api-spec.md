# policy-service — API Specification

| Spec version | Date | Change |
|---|---|---|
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
| 403 | `customer_deactivated` |
| 404 | `quote_not_found` |
| 409 | `quote_already_used` / `vehicle_already_insured` |
| 422 | `quote_expired` / `invalid_start_date` / `validation_error` |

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
| 403 | `customer_deactivated` |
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

## 11. Probes 🔓
`GET /health` → `200 {"status": "ok", "service": "policy-service"}` · `GET /ready` → 200 / 503.

## Consumed events
| Event | Effect |
|---|---|
| `customer.deactivated` | Record customer as deactivated (POL-BR-08); idempotent on `event_id` (POL-BR-19). |

## Common auth errors
`401 not_authenticated`, `401 invalid_token`, `403 forbidden` — as customer-service.
