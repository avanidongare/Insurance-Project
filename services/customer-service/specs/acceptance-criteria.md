# customer-service — Acceptance Criteria

Format: Given / When / Then. Each AC lists the rules it verifies.

| ID | Scenario | Rules |
|---|---|---|
| AC-CUS-01 | **Given** valid registration data **When** POST /customers **Then** 201, body is CustomerResponse with `status=ACTIVE`, phone normalised, email lower-cased, `Location` header set, and a `customer.registered` event is published. | FR-CUS-01, CUS-BR-01, 05, 17 |
| AC-CUS-02 | **Given** an account with `a@x.com` exists **When** registering `A@X.com ` **Then** 409 `email_already_registered`. | CUS-BR-01 |
| AC-CUS-03 | **Given** DOB making the applicant 17 years 364 days old **When** registering **Then** 422 `underage_customer`; exactly 18 today → 201. | CUS-BR-03 |
| AC-CUS-04 | **Given** a weak password (no digit / < 10 chars / no upper / no lower) **When** registering **Then** 422 `validation_error`. | CUS-BR-04 |
| AC-CUS-05 | **Given** an invalid phone / pincode / name / unknown extra field **When** registering **Then** 422 `validation_error` with `errors[]`. | CUS-BR-05, 06, 07 |
| AC-CUS-06 | **Given** a registered customer **When** logging in with correct credentials **Then** 200 with a bearer JWT whose claims contain `sub`, `role=CUSTOMER`, `iss`, `aud`, `exp`, `jti`. | FR-CUS-02, CUS-BR-18 |
| AC-CUS-07 | **Given** an unknown email or wrong password **When** logging in **Then** 401 `invalid_credentials` with identical `detail`. | CUS-BR-09 |
| AC-CUS-08 | **Given** 5 consecutive wrong passwords **When** logging in with the correct password **Then** 401 `invalid_credentials`; after the lock period it succeeds and the counter resets. | CUS-BR-08 |
| AC-CUS-09 | **Given** a deactivated account **When** logging in with the correct password **Then** 403 `account_deactivated`. | CUS-BR-10 |
| AC-CUS-10 | **Given** an authenticated customer **When** GET /customers/me **Then** 200 with own profile; without token → 401 `not_authenticated`; tampered/expired token → 401 `invalid_token`. | FR-CUS-03, SEC-01 |
| AC-CUS-11 | **Given** an authenticated customer **When** PATCH /customers/me with a new phone **Then** 200 with updated phone and `customer.updated` with `changed_fields=["phone"]`. | FR-CUS-03, CUS-BR-17 |
| AC-CUS-12 | **Given** an authenticated customer **When** PATCH /customers/me with `email` **Then** 422 and email unchanged; with `{}` → 422; with identical values → 200 and no event. | CUS-BR-02, CUS-BR-16 |
| AC-CUS-13 | **Given** an authenticated customer **When** changing password with the correct current password **Then** 204 and the new password works, old one fails; wrong current → 400 `invalid_current_password`; same password → 422 `password_reuse`. | CUS-BR-14 |
| AC-CUS-14 | **Given** customer A **When** GET /customers/{B.id} **Then** 404 `customer_not_found`; GET /customers/{A.id} → 200. | CUS-BR-11 |
| AC-CUS-15 | **Given** an ADJUSTER **When** GET /customers/{id} **Then** 200; GET /customers (list) → 403. | CUS-BR-11, 12 |
| AC-CUS-16 | **Given** ADMIN **When** GET /customers?limit=2 **Then** 200 with `items` ≤ 2, `total`, ordering newest first; `status` filter works. | FR-CUS-05 |
| AC-CUS-17 | **Given** ADMIN **When** deactivating a customer **Then** 200 `DEACTIVATED`, `customer.deactivated` published, customer can no longer log in or use /me (403); repeat → 409 `account_already_deactivated`. | CUS-BR-10, 13 |
| AC-CUS-18 | **Given** ADMIN **When** POST /staff role ADJUSTER **Then** 201 and that adjuster can log in with `role=ADJUSTER`; CUSTOMER calling POST /staff → 403. | CUS-BR-12, 15 |
| AC-CUS-19 | **Given** `BOOTSTRAP_ADMIN_*` env set **When** the service starts **Then** an ADMIN account exists and can log in; restarting does not duplicate it. | CUS-BR-15 |
| AC-CUS-20 | **Given** any request **When** it completes **Then** the response has `X-Correlation-ID` (echoed if supplied) and a JSON request log line without PII is emitted. | NFR-05, SEC-06 |
| AC-CUS-21 | **Given** the service is running **When** GET /health and /ready **Then** 200. | NFR-05 |
| AC-CUS-22 | **Given** passwords stored **When** inspecting the DB **Then** only `pbkdf2_sha256$…` hashes exist, never plaintext. | CUS-BR-19 |
| AC-CUS-23 | **Given** a SYSTEM token **When** `GET /internal/customers/{id}` **Then** 200 with only `customer_id`, `status`, `customer_since`; a CUSTOMER/ADJUSTER/ADMIN token → 403; unknown id → 404. | CUS-BR-20 |
| AC-CUS-24 | **Given** a customer "Rahul Nair", DOB 1985-07-21 **When** POST /customers/me/kyc with PAN `ABCPN1234K`, a Verhoeff-valid Aadhaar, the same name and DOB **Then** 200 `kyc_status=VERIFIED`, `pan_masked=XXXXXX234K`, GET /customers/me shows `kyc_status=VERIFIED`, a `customer.kyc_verified` event is published, and no table contains the full PAN or Aadhaar. | CUS-BR-21, 23, 25 |
| AC-CUS-25 | **Given** a wrong PAN format / PAN 5th letter ≠ surname initial / bad Aadhaar check digit / another name / another DOB **When** submitting KYC **Then** 422 `kyc_verification_failed` with an `errors[]` entry on exactly the failing fields; status `FAILED` with the reasons. | CUS-BR-21, 22 |
| AC-CUS-26 | **Given** KYC VERIFIED **When** submitting again **Then** 409 `kyc_already_verified`; **When** PATCH /me with a new `full_name` **Then** 409 `kyc_name_locked`. | CUS-BR-24 |
| AC-CUS-27 | **Given** customer A verified with a PAN **When** customer B submits the same PAN **Then** 409 `kyc_identity_in_use`. | CUS-BR-23 |
| AC-CUS-28 | **Given** 5 failed KYC submissions within 24 h **When** submitting a 6th **Then** 429 `kyc_attempts_exceeded`; 24 h after the first failure submissions are accepted again. | CUS-BR-24 |
| AC-CUS-29 | **Given** a SYSTEM token **When** GET /internal/customers/{id} **Then** the body includes `kyc_status`. | CUS-BR-25 |
| AC-CUS-30 | **Given** any `/api/v1` request (e.g. ADJUSTER GET /customers/{id}) **When** it completes **Then** one `access_audit_log` row records actor, role, `read`, route, `customer` and id, status and outcome; ADMIN GET /access-log returns it newest first; a CUSTOMER → 403. | CUS-BR-26, SEC-12 |
| AC-CUS-31 | **Given** 21 logins from one IP within a minute **Then** the 21st returns `429 rate_limited` with `Retry-After`; a request with `Content-Type: text/plain` returns 415; a 2 MiB body returns 413; every response carries the SEC-15 headers. | CUS-BR-27, SEC-15 |
