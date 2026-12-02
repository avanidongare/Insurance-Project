# customer-service — API Specification

| Spec version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-01 | Initial |

Base URL (local): `http://localhost:8001`. Conventions: `skill.md` §5. All errors are
`application/problem+json`:

```json
{"type": "email_already_registered", "title": "Conflict", "status": 409,
 "detail": "An account with this email already exists.", "instance": "/api/v1/customers",
 "correlation_id": "…", "errors": null}
```

`errors` is a list of `{loc, msg, type}` for `validation_error` only.

## Schemas

**AddressIn / AddressOut**

| Field | Type | Constraints |
|---|---|---|
| `line1` | string | 1–200 |
| `line2` | string \| null | ≤ 200 |
| `city` | string | 1–100 |
| `state` | string | 1–100 |
| `pincode` | string | CUS-BR-06 `^[1-9][0-9]{5}$` |

**CustomerResponse**

| Field | Type |
|---|---|
| `id` | uuid string |
| `full_name` | string |
| `email` | string |
| `phone` | string (`+91XXXXXXXXXX`) |
| `date_of_birth` | date `YYYY-MM-DD` |
| `address` | AddressOut |
| `status` | `ACTIVE` \| `DEACTIVATED` |
| `created_at`, `updated_at` | datetime (UTC ISO-8601) |

---

## 1. Register — `POST /api/v1/customers` 🔓

Request `RegisterCustomerRequest` (extra fields forbidden):

| Field | Type | Constraints |
|---|---|---|
| `full_name` | string | CUS-BR-07 |
| `email` | email | ≤ 254, CUS-BR-01 |
| `phone` | string | CUS-BR-05 |
| `date_of_birth` | date | CUS-BR-03 |
| `password` | string | CUS-BR-04 |
| `address` | AddressIn | |

| Status | Body / `type` | When |
|---|---|---|
| 201 | CustomerResponse, `Location: /api/v1/customers/{id}` | success |
| 409 | `email_already_registered` | CUS-BR-01 |
| 422 | `underage_customer` | CUS-BR-03 |
| 422 | `validation_error` | schema / format |

Side effect: `customer.registered` → outbox.

## 2. Login — `POST /api/v1/auth/token` 🔓

Request `{ "email": string, "password": string (1–128) }`

| Status | Body / `type` | When |
|---|---|---|
| 200 | `{access_token, token_type: "bearer", expires_in (seconds), account_id, role}` | success |
| 401 | `invalid_credentials` | unknown email, wrong password, locked (CUS-BR-08/09) |
| 403 | `account_deactivated` | correct password, deactivated (CUS-BR-10) |
| 422 | `validation_error` | malformed |

## 3. Get own profile — `GET /api/v1/customers/me` (CUSTOMER)

| Status | Body / `type` |
|---|---|
| 200 | CustomerResponse |
| 401 | `not_authenticated` / `invalid_token` |
| 403 | `forbidden` (non-CUSTOMER role) / `account_deactivated` |

## 4. Update own profile — `PATCH /api/v1/customers/me` (CUSTOMER)

Request `UpdateCustomerRequest` (extra fields forbidden → `email` rejected, CUS-BR-02); all optional, ≥ 1 required:
`full_name`, `phone`, `address` (full AddressIn object).

| Status | Body / `type` |
|---|---|
| 200 | CustomerResponse |
| 401 / 403 | as above |
| 422 | `validation_error` |

Side effect: `customer.updated {customer_id, changed_fields}` when something changed (CUS-BR-16).

## 5. Change password — `POST /api/v1/customers/me/password` (any authenticated role)

Request `{ "current_password": string, "new_password": string }`

| Status | Body / `type` |
|---|---|
| 204 | — |
| 400 | `invalid_current_password` |
| 422 | `password_reuse` / `validation_error` |

## 6. Get customer — `GET /api/v1/customers/{customer_id}` (CUSTOMER self, ADJUSTER, ADMIN)

| Status | Body / `type` |
|---|---|
| 200 | CustomerResponse |
| 404 | `customer_not_found` (also for other customers' ids — CUS-BR-11) |

## 7. List customers — `GET /api/v1/customers?limit=20&offset=0&status=ACTIVE` (ADMIN)

| Status | Body / `type` |
|---|---|
| 200 | `{items: CustomerResponse[], total, limit, offset}` ordered by `created_at` desc |
| 403 | `forbidden` |

## 8. Deactivate — `POST /api/v1/customers/{customer_id}/deactivate` (ADMIN)

| Status | Body / `type` |
|---|---|
| 200 | CustomerResponse (`status: DEACTIVATED`) |
| 404 | `customer_not_found` |
| 409 | `account_already_deactivated` / `cannot_deactivate_self` |

Side effect: `customer.deactivated`.

## 9. Create staff — `POST /api/v1/staff` (ADMIN)

Request `{ "display_name": string 2–100, "email": email, "password": string (CUS-BR-04), "role": "ADJUSTER" | "ADMIN" }`

| Status | Body / `type` |
|---|---|
| 201 | `{id, display_name, email, role, status, created_at}` |
| 409 | `email_already_registered` |
| 403 | `forbidden` |

## 10. Probes 🔓
- `GET /health` → `200 {"status": "ok", "service": "customer-service"}`
- `GET /ready` → `200 {"status": "ready"}` when DB reachable, else `503 {"status": "unavailable"}`.

## Common auth errors (all protected endpoints)
| Status | `type` | When |
|---|---|---|
| 401 | `not_authenticated` | missing bearer token (`WWW-Authenticate: Bearer`) |
| 401 | `invalid_token` | bad signature, expired, wrong iss/aud |
| 403 | `forbidden` | role not allowed |
