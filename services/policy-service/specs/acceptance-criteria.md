# policy-service — Acceptance Criteria

| ID | Scenario | Rules |
|---|---|---|
| AC-POL-01 | **Given** a customer **When** requesting a COMPREHENSIVE quote for a 3-year-old 1197 cc car with IDV ₹5,00,000 **Then** 201 with premium TP 3416.00, OD 10000.00, net 13416.00, GST 2414.88, total 15830.88, `sum_insured` 500000.00, `valid_until` = now + 7 days. | POL-BR-01, 02, 05 |
| AC-POL-02 | **Given** a THIRD_PARTY quote request **Then** OD = 0.00, `idv` null, `sum_insured` 750000.00, TP from the tariff (all 7 bands). | POL-BR-01, 02 |
| AC-POL-03 | **Given** invalid vehicle data (registration, year in future, cc out of range) or COMPREHENSIVE without IDV **Then** 422 `validation_error`. | POL-BR-02, 03 |
| AC-POL-04 | **Given** a 16-year-old vehicle **When** quoting COMPREHENSIVE **Then** 422 `vehicle_too_old_for_comprehensive`; THIRD_PARTY → 201. Age 15 → 201 with factor 1.25. | POL-BR-04 |
| AC-POL-05 | **Given** a valid quote **When** purchasing without start_date **Then** 201, ACTIVE, start today, end = start + 1 year − 1 day, `policy_number` matches `POL-\d{4}-[0-9A-F]{8}`, `policy.purchased` published, history has PURCHASED. | POL-BR-06, 17, 18 |
| AC-POL-06 | **Given** a quote already used / older than 7 days / owned by someone else **When** purchasing **Then** 409 `quote_already_used` / 422 `quote_expired` / 404 `quote_not_found`. | POL-BR-05 |
| AC-POL-07 | **Given** start_date yesterday or today + 31 **Then** 422 `invalid_start_date`; today + 30 → 201. | POL-BR-06 |
| AC-POL-08 | **Given** an ACTIVE policy on `MH12AB1234` **When** purchasing another for `MH-12-AB-1234` **Then** 409 `vehicle_already_insured`; after cancelling the first → 201. | POL-BR-03, 07 |
| AC-POL-09 | **Given** customer A **When** reading customer B's policy or history **Then** 404; ADJUSTER reads both; listing as A shows only A's policies; ADJUSTER can filter by `customer_id` and `status`. | POL-BR-15 |
| AC-POL-10 | **Given** an ACTIVE policy whose `end_date` has passed **When** it is read (any endpoint, including internal) **Then** status EXPIRED and exactly one `policy.expired` is published, even after repeated reads. | POL-BR-09 |
| AC-POL-11 | **Given** ACTIVE policies past `end_date` **When** `POST /internal/jobs/expire-policies` (SYSTEM or ADMIN) **Then** `{expired: n}`; second call → 0; CUSTOMER → 403. | POL-BR-09 |
| AC-POL-12 | **Given** an ACTIVE policy 31 days before end **When** renewing **Then** 422 `renewal_window_not_open`; at 30 days → 200 with term_number 2, start = old end + 1, end one term later, `policy.renewed` published. | POL-BR-10, 13 |
| AC-POL-13 | **Given** an EXPIRED policy 90 days after end **When** renewing **Then** 200 ACTIVE with term starting today; at 91 days → 422 `renewal_grace_period_elapsed`. | POL-BR-11 |
| AC-POL-14 | **Given** a CANCELLED policy **When** renewing (any date) **Then** 409 `policy_cancelled_cannot_renew` and nothing changes. | **BR-03**, POL-BR-12 |
| AC-POL-15 | **Given** an ACTIVE policy **When** the owner cancels with a reason **Then** 200 CANCELLED with `cancelled_at`, `policy.cancelled` with reason, history CANCELLED; again → 409 `policy_already_cancelled`; EXPIRED → 409 `invalid_state_transition`; reason "no" → 422; ADMIN can cancel; other customer → 404. | POL-BR-14, 15 |
| AC-POL-16 | **Given** a `customer.deactivated` event (delivered twice) **When** that customer quotes, purchases or renews **Then** 403 `customer_deactivated`; the event is processed once. | POL-BR-08, 19 |
| AC-POL-17 | **Given** a SYSTEM token **When** `GET /internal/policies/{id}` **Then** 200 with effective status and cover data; CUSTOMER/ADJUSTER token → 403; unknown id → 404. | POL-BR-16 |
| AC-POL-18 | **Given** a JWT issued by customer-service **When** calling policy-service **Then** it is accepted (shared issuer/audience/secret). | SEC-01 |
| AC-POL-19 | Probes, correlation id and problem+json as customer-service (AC-CUS-20/21). | NFR-05, AR-10 |
| AC-POL-20 | **Given** the packaged wordings **When** the service starts **Then** both policy types load with a `wording_version` and unique clause ids; a wording with a duplicate id or unknown section/category fails to load. | POL-BR-21 |
| AC-POL-21 | **Given** a SYSTEM token **When** searching COMPREHENSIVE for "driver was drunk and hit a divider" (category COLLISION) **Then** 200 with the accidental-damage COVER clause and the alcohol EXCLUSION among the passages, only COMPREHENSIVE clauses, ≤ `k` passages, scores descending, and `wording_version`; same request twice → identical result. | POL-BR-22, 24 |
| AC-POL-22 | **Given** THIRD_PARTY and category COLLISION **Then** the own-damage EXCLUSION is returned; **given** a query with no matching words and category null **Then** 200 with `passages = []`. | POL-BR-21, 22 |
| AC-POL-23 | **Given** a CUSTOMER, ADJUSTER or ADMIN token **Then** 403; `k = 0`, `k = 13`, an empty query or an unknown policy type → 422; the query text never appears in the logs. | POL-BR-22, 23, AR-13 |
| AC-POL-24 | **Given** `WORDING_SOURCE=azure_blob` **When** the container holds valid `COMPREHENSIVE.md` and `THIRD_PARTY.md` blobs under the prefix **Then** the search serves them (same ranking and `wording_version` as the same files read locally); blobs outside the prefix or not ending in `.md` are ignored. | POL-BR-25 |
| AC-POL-25 | **Given** a loaded set **When** a refresh fails (storage error or invalid blob) **Then** searches keep returning the previous set; **when** a later refresh succeeds with a new version **Then** searches return the new `wording_version`. | POL-BR-26 |
| AC-POL-26 | **Given** `azure_blob` and the container unreachable at start-up **Then** the service starts, policy endpoints work, and the search returns `503 wording_unavailable`; a policy type absent from the set also → 503. | POL-BR-26 |
