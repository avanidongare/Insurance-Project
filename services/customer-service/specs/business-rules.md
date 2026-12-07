# customer-service — Business Rules

| Spec version | Date | Change |
|---|---|---|
| 1.3 | 2026-12-03 | HTTP security guardrails: headers, body-size and media-type checks, rate limits (CUS-BR-27, SEC-15) |
| 1.2 | 2026-12-03 | KYC verification required to buy and claim (CUS-BR-21…25, FR-CUS-06); access audit (CUS-BR-26, SEC-12) |
| 1.1 | 2026-12-03 | Internal customer lookup for claim-service's decision recommendation (CUS-BR-20) |
| 1.0 | 2026-12-01 | Initial specification (FR-CUS-01…05) |

Platform rules referenced: BR-09, BR-10, BR-12, SEC-01…SEC-07, AR-06, AR-13.

## Identity model
- An **Account** holds credentials, role and status (`ACTIVE` | `DEACTIVATED`). Roles: `CUSTOMER`, `ADJUSTER`, `ADMIN`.
- A **Customer profile** exists only for `CUSTOMER` accounts (1:1, same id). Staff accounts have no profile.

## Rules

| ID | Rule | Trace |
|---|---|---|
| CUS-BR-01 | Email is trimmed and lower-cased, and must be unique across all accounts. Duplicate → `409 email_already_registered`. | BR-10 |
| CUS-BR-02 | Email cannot be changed after registration (not accepted by the update endpoint). | BR-10 |
| CUS-BR-03 | Customer must be **≥ 18 years old** on the registration date (birthday on that date counts). DOB must not be in the future and age must be ≤ 120. Violation → `422 underage_customer` / `422 validation_error`. | BR-09 |
| CUS-BR-04 | Password policy: 10–128 chars, ≥ 1 uppercase, ≥ 1 lowercase, ≥ 1 digit. | SEC-03 |
| CUS-BR-05 | Mobile number: optional `+91`/`91`/`0` prefix, spaces/hyphens ignored, then 10 digits starting 6–9. Stored normalised as `+91XXXXXXXXXX`. | domain formats |
| CUS-BR-06 | PIN code: exactly 6 digits, first digit 1–9. | domain formats |
| CUS-BR-07 | Full name: 2–100 chars; letters, spaces, `.`, `'`, `-`. Collapsed whitespace. | — |
| CUS-BR-08 | **Lockout:** after `LOGIN_MAX_FAILED_ATTEMPTS` (default 5) consecutive failed logins the account is locked for `LOGIN_LOCKOUT_MINUTES` (default 15). A successful login resets the counter. | SEC-03 |
| CUS-BR-09 | Login failures for unknown email, wrong password or locked account all return the **same** `401 invalid_credentials` response. | SEC-07 |
| CUS-BR-10 | A **deactivated** account cannot log in: correct password → `403 account_deactivated`. Authenticated calls to `/customers/me*` by a deactivated account → `403 account_deactivated`. | BR-12 |
| CUS-BR-11 | A CUSTOMER may only read/update their own profile. Requesting another customer's id → `404 customer_not_found` (no existence disclosure). ADJUSTER and ADMIN may read any customer. | SEC-04, AR-13 |
| CUS-BR-12 | Only ADMIN may list customers, deactivate accounts and create staff accounts; other roles → `403 forbidden`. | FR-CUS-05 |
| CUS-BR-13 | Deactivating an already deactivated account → `409 account_already_deactivated`. Admins cannot deactivate themselves → `409 cannot_deactivate_self`. | — |
| CUS-BR-14 | Change password requires the correct current password (`400 invalid_current_password`); the new password must satisfy CUS-BR-04 and differ from the current one (`422 password_reuse`). | FR-CUS-04 |
| CUS-BR-15 | Self-registration always creates role `CUSTOMER`. Staff (`ADJUSTER`/`ADMIN`) are created only by ADMIN or the bootstrap admin from env (`BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD`) at startup if no account with that email exists. | SEC-04 |
| CUS-BR-16 | A profile update must contain at least one field (`422 validation_error`). If nothing actually changes, no event is published. | — |
| CUS-BR-17 | Events `customer.registered`, `customer.updated` (with `changed_fields`), `customer.deactivated` are written to the outbox in the same transaction as the state change. Event payloads contain no password data. | AR-06 |
| CUS-BR-18 | Access tokens: JWT HS256 with `sub` (account id), `role`, `iss`, `aud`, `iat`, `exp` (= `JWT_EXPIRES_MINUTES`, default 30, max 60), `jti`. | SEC-01 |
| CUS-BR-20 | **Internal lookup** `GET /internal/customers/{customer_id}` — SYSTEM tokens only (other roles → 403). Returns only `customer_id`, `status` and `customer_since` (registration date); no name, contact, address or date of birth (data minimisation). Unknown id → `404 customer_not_found`. Used by claim-service (CLM-BR-31). | AR-02, SEC-06 |
| CUS-BR-21 | **KYC submission** `POST /api/v1/customers/me/kyc` (CUSTOMER, own account only) with `pan`, `aadhaar_number`, `name_on_id`, `date_of_birth`. Verification is **automatic and synchronous** (FR-CUS-06): all checks of CUS-BR-22 pass → status `VERIFIED`, `verified_at` set, event `customer.kyc_verified {customer_id}` in the same transaction. Any check fails → `422 kyc_verification_failed` with one `errors[]` entry per failing field (`loc: ["body", <field>]`, `msg`, `type`), status `FAILED`, the reasons stored. | FR-CUS-06, AR-06 |
| CUS-BR-22 | **KYC checks** (no external registry in v1): `pan` upper-cased, `^[A-Z]{5}[0-9]{4}[A-Z]$`, 4th character `P` (individual), 5th character = first letter of the last word of `name_on_id` → else `invalid_pan` / `pan_name_mismatch`; `aadhaar_number` (spaces/hyphens removed) 12 digits, first digit 2–9, valid **Verhoeff** check digit → else `invalid_aadhaar`; `name_on_id` (normalised like CUS-BR-07, case-insensitive) equals the profile's `full_name` → else `name_mismatch`; `date_of_birth` equals the profile's → else `dob_mismatch`. | FR-CUS-06 |
| CUS-BR-23 | **KYC data minimisation** (SEC-14): the full PAN and Aadhaar numbers are never stored, logged or returned. Stored: `pan_last4`, `aadhaar_last4`, and HMAC-SHA256 digests keyed with `KYC_HASH_KEY` (secret, ≥ 32 bytes; the dev default is refused when `ENV=production`). A PAN or Aadhaar digest already VERIFIED for another customer → `409 kyc_identity_in_use` (one identity, one account). | SEC-06, SEC-14 |
| CUS-BR-24 | **KYC lifecycle:** `NOT_STARTED` → `VERIFIED` (final) or `FAILED` (retry allowed). Submitting after VERIFIED → `409 kyc_already_verified`. More than 5 failed submissions within 24 h → `429 kyc_attempts_exceeded` until 24 h after the first of them (stops guessing ID numbers). After VERIFIED, changing `full_name` → `409 kyc_name_locked` (the name is bound to the verified ID). Customers registered before KYC existed start at `NOT_STARTED`. | SEC-14 |
| CUS-BR-25 | **KYC visibility:** `GET /api/v1/customers/me/kyc` returns `kyc_status`, `verified_at`, `pan_masked` (`XXXXXX` + last 4), `aadhaar_masked` (`XXXX XXXX ` + last 4) and the last failure reasons. CustomerResponse carries `kyc_status` (staff see it on any customer). The internal lookup (CUS-BR-20) adds `kyc_status` for policy-service (POL-BR-27) and claim-service (CLM-BR-37). | FR-CUS-06, AR-02 |
| CUS-BR-26 | **Access audit** per SEC-12: every `/api/v1/*` and `/internal/*` request is recorded in `access_audit_log`; ADMIN reads it at `GET /api/v1/access-log`. | SEC-12 |
| CUS-BR-19 | Passwords stored only as PBKDF2-HMAC-SHA256 hashes (per-account random salt, `PASSWORD_HASH_ITERATIONS`, ≥ 600 000 when `ENV=production`). | SEC-02 |
| CUS-BR-27 | **HTTP security guardrails** per SEC-15. Routes: `auth`: `POST /api/v1/auth/token`, `POST /api/v1/customers`; `ai`: `POST /api/v1/customers/me/kyc`. Over a limit → `429 rate_limited` with `Retry-After`; oversized body → `413 payload_too_large`; wrong media type → `415 unsupported_media_type`. | SEC-15 |

## Accepted risks
- Tokens issued before deactivation remain valid until expiry (≤ 30 min) for endpoints of other services;
  customer-service itself re-checks status (CUS-BR-10). Roadmap: token revocation list.

## Open questions
- KYC against an external registry (NSDL PAN / UIDAI Aadhaar e-KYC) — roadmap; v1 checks format, checksum and profile match only.
- Email verification flow — deferred (notification-service dependency).
