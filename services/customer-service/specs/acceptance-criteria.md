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
