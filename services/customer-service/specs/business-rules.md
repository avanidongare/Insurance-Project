# customer-service — Business Rules

| Spec version | Date | Change |
|---|---|---|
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
| CUS-BR-19 | Passwords stored only as PBKDF2-HMAC-SHA256 hashes (per-account random salt, `PASSWORD_HASH_ITERATIONS`, ≥ 600 000 when `ENV=production`). | SEC-02 |

## Accepted risks
- Tokens issued before deactivation remain valid until expiry (≤ 30 min) for endpoints of other services;
  customer-service itself re-checks status (CUS-BR-10). Roadmap: token revocation list.

## Open questions
- KYC (PAN/Aadhaar) verification — deferred to v2.
- Email verification flow — deferred (notification-service dependency).
