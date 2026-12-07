# customer-service — Test Scenarios

Legend: **U** = unit (`services/customer-service/tests/unit`), **I** = integration
(`services/customer-service/tests/integration`), **C** = contract (`tests/api-contract`), **P** = performance.

| # | Scenario | Type | AC / Rule | Test |
|---|---|---|---|---|
| 1 | Age exactly 18 today accepted; 1 day short rejected; future DOB rejected; > 120 rejected | U | AC-CUS-03 | `test_domain.py::test_age_rule_boundaries` |
| 2 | Password policy matrix (8 cases) | U | AC-CUS-04 | `test_domain.py::test_password_policy` |
| 3 | Phone normalisation (`9876543210`, `+91 98765-43210`, `09876543210`, `919876543210`) and rejects (`5876543210`, `98765`) | U | CUS-BR-05 | `test_domain.py::test_phone_normalisation` |
| 4 | Pincode and name validation | U | CUS-BR-06/07 | `test_domain.py::test_pincode_and_name` |
| 5 | Lockout state machine: 5 failures lock, lock expires, success resets | U | AC-CUS-08 | `test_domain.py::test_lockout_*` |
| 6 | Password hashing round trip, unique salts, constant-time verify, rejects malformed | U | AC-CUS-22 | `tests/unit/test_shared_security.py` |
| 7 | JWT issue/verify, expired, wrong audience, tampered | U | AC-CUS-06/10 | `tests/unit/test_shared_security.py` |
| 8 | Use case: register publishes event in outbox; duplicate email raises Conflict | U | AC-CUS-01/02 | `test_use_cases.py` |
| 9 | Use case: update with no changes emits no event | U | AC-CUS-12 | `test_use_cases.py` |
| 10 | Register happy path + Location + event | I | AC-CUS-01 | `test_api_customers.py::test_register_success` |
| 11 | Duplicate email (case/whitespace) | I | AC-CUS-02 | `test_register_duplicate_email` |
| 12 | Underage + boundary | I | AC-CUS-03 | `test_register_age_boundary` |
| 13 | Validation errors parametrized incl. extra field | I | AC-CUS-04/05 | `test_register_validation_errors` |
| 14 | Login success + JWT claims | I | AC-CUS-06 | `test_api_auth.py::test_login_success_claims` |
| 15 | Uniform 401 | I | AC-CUS-07 | `test_login_uniform_failure` |
| 16 | Lockout + unlock with frozen clock | I | AC-CUS-08 | `test_login_lockout_and_unlock` |
| 17 | Deactivated login 403 | I | AC-CUS-09 | `test_api_admin.py::test_deactivate_flow` |
| 18 | /me auth matrix (none, tampered, expired, valid) | I | AC-CUS-10 | `test_api_customers.py::test_me_auth_matrix` |
| 19 | PATCH phone → event changed_fields | I | AC-CUS-11 | `test_update_profile_publishes_event` |
| 20 | PATCH email / {} / no-op | I | AC-CUS-12 | `test_update_profile_rules` |
| 21 | Change password flows | I | AC-CUS-13 | `test_change_password` |
| 22 | IDOR → 404 | I | AC-CUS-14 | `test_get_other_customer_returns_404` |
| 23 | Adjuster read / list forbidden | I | AC-CUS-15 | `test_api_admin.py::test_adjuster_permissions` |
| 24 | Admin list pagination + filter | I | AC-CUS-16 | `test_admin_list_pagination` |
| 25 | Deactivate + repeat + self | I | AC-CUS-17 | `test_deactivate_flow` |
| 26 | Staff creation & login | I | AC-CUS-18 | `test_create_staff` |
| 27 | Bootstrap admin idempotent | I | AC-CUS-19 | `test_bootstrap_admin_idempotent` |
| 28 | Correlation id + PII-free logs | I | AC-CUS-20 | `test_observability.py` |
| 29 | Health / ready | I | AC-CUS-21 | `test_observability.py::test_probes` |
| 30 | Password stored hashed in DB | I | AC-CUS-22 | `test_api_customers.py::test_password_not_stored_plaintext` |
| 31 | OpenAPI paths/methods/status codes match api-spec | C | AR-09 | `tests/api-contract/test_customer_contract.py` |
| 32 | Error responses are problem+json with correlation_id | C | AR-10 | same |
| 33 | p95 of GET /me and POST /auth/token under budget (in-process) | P | NFR-01 | `tests/performance/test_customer_latency.py` |
| 34 | Internal lookup: SYSTEM only, minimal fields, 404 | I | AC-CUS-23 | `test_api_internal.py` |
| 35 | PAN rules (format, 4th char P, surname initial), Aadhaar Verhoeff matrix, name/DOB match | U | AC-CUS-25 | `test_kyc.py` |
| 36 | KYC verified end to end, masked fields, event, no raw PAN/Aadhaar in DB | I | AC-CUS-24 | `test_api_kyc.py::test_kyc_verified` |
| 37 | Field-level 422 errors per failing check | I | AC-CUS-25 | `test_api_kyc.py::test_kyc_failures_are_field_errors` |
| 38 | Already verified, name locked, identity in use | I | AC-CUS-26, 27 | `test_api_kyc.py` |
| 39 | Attempt limit 5 / 24 h | I | AC-CUS-28 | `test_api_kyc.py::test_kyc_attempt_limit` |
| 40 | Internal lookup has kyc_status | I | AC-CUS-29 | `test_api_internal.py` |
| 41 | Access audit row per request; ADMIN-only access log | I | AC-CUS-30 | `test_api_access_log.py` |
