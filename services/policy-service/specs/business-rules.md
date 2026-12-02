# policy-service — Business Rules

| Spec version | Date | Change |
|---|---|---|
| 1.2 | 2026-12-02 | Wordings can be served from Azure Blob Storage with periodic refresh (POL-BR-25, 26) |
| 1.1 | 2026-12-02 | Policy wordings + clause retrieval for claim-service's coverage check (POL-BR-21…24, FR-CLM-07) |
| 1.0 | 2026-12-01 | Initial specification (FR-POL-01…06) |

Platform rules referenced: **BR-03**, **BR-11**, BR-12, NFR-06, NFR-08, SEC-04, AR-06, AR-07, AR-13.

## Concepts
- **Quote** — a priced, time-limited, single-use offer for one vehicle and one policy type.
- **Policy** — contract for one vehicle. One *current term* (`start_date`…`end_date`); `term_number` increments on
  renewal; `inception_date` is the first term's start.
- **Business date** — "today" is evaluated in India Standard Time (UTC+05:30, no DST) from the service clock.

## Rules

| ID | Rule | Trace |
|---|---|---|
| POL-BR-01 | **Premium.** `tp_premium` from the third-party tariff (table below). `od_premium` (COMPREHENSIVE only) = `idv × base_od_rate × age_factor`. `net = tp + od`; `gst = 18 % × net`; `total = net + gst`. Every amount is a `Decimal` rounded half-up to 0.01. | FR-POL-01 |
| POL-BR-02 | `idv` is **required** for COMPREHENSIVE, ₹10,000 ≤ idv ≤ ₹1,00,00,000. For THIRD_PARTY `idv` is ignored (stored null). `sum_insured` = idv (COMPREHENSIVE) or ₹7,50,000 third-party property-damage limit (THIRD_PARTY). | FR-POL-01 |
| POL-BR-03 | Vehicle: registration normalised (spaces/hyphens removed, upper-case) and must match `^[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}$`; `manufacture_year` 1980…current year; `engine_cc` 50…8000; `vehicle_type` PRIVATE_CAR \| TWO_WHEELER; `make`/`model` 1–50 chars. | domain formats |
| POL-BR-04 | COMPREHENSIVE is not offered for vehicles older than 15 years (age = business year − manufacture_year) → `422 vehicle_too_old_for_comprehensive`. | — |
| POL-BR-05 | A quote is valid for `QUOTE_VALIDITY_DAYS` (default 7) from creation, can be used **once**, and only by the customer who requested it (others → `404 quote_not_found`). Used → `409 quote_already_used`; expired → `422 quote_expired`. | FR-POL-02 |
| POL-BR-06 | Purchase: `start_date` defaults to today and must be within [today, today + `MAX_START_DELAY_DAYS` (30)] → else `422 invalid_start_date`. Term = 1 year less 1 day (`end_date = start + 1 year − 1 day`; 29 Feb → 28 Feb). New policy status **ACTIVE**; `policy_number` = `POL-<YYYY>-<8 hex>`. | FR-POL-02 |
| POL-BR-07 | At most **one ACTIVE policy per vehicle registration** → `409 vehicle_already_insured`. | — |
| POL-BR-08 | A customer deactivated in customer-service (event `customer.deactivated`) cannot quote, purchase or renew → `403 customer_deactivated`. Existing policies are not changed. | BR-12 |
| POL-BR-09 | **Expiry.** An ACTIVE policy with `end_date < today` becomes **EXPIRED**. Applied by (a) the sweep job (`EXPIRY_SWEEP_INTERVAL_SECONDS`, and `POST /internal/jobs/expire-policies`) and (b) read-repair before every read or command touching the policy, so no API ever returns a stale ACTIVE. `policy.expired` is emitted exactly once per expiry. | FR-POL-06 |
| POL-BR-10 | **Renew ACTIVE:** allowed when `end_date − RENEWAL_WINDOW_DAYS (30) ≤ today ≤ end_date`. New term: `start = old end + 1 day`, `end = start + 1 year − 1 day`. Earlier → `422 renewal_window_not_open`. | BR-11 |
| POL-BR-11 | **Renew EXPIRED:** allowed when `today ≤ end_date + RENEWAL_GRACE_DAYS (90)`. New term starts **today**. Later → `422 renewal_grace_period_elapsed`. Status returns to ACTIVE. | BR-11 |
| POL-BR-12 | **A CANCELLED policy can never be renewed** → `409 policy_cancelled_cannot_renew`. CANCELLED is terminal. | **BR-03** |
| POL-BR-13 | Renewal re-prices the policy at the new term start (age factor) and re-applies POL-BR-04 and POL-BR-07/08. `term_number` += 1. | BR-11 |
| POL-BR-14 | **Cancel:** only ACTIVE policies; reason 5–500 chars. EXPIRED → `409 invalid_state_transition`; CANCELLED → `409 policy_already_cancelled`. | FR-POL-05 |
| POL-BR-15 | **Authorisation.** CUSTOMER: quote, purchase, renew, cancel, read — own resources only (others → 404). ADJUSTER: read all. ADMIN: read all, cancel any. SYSTEM: internal endpoints. | SEC-04, AR-13 |
| POL-BR-16 | `GET /internal/policies/{id}` (SYSTEM only) returns the effective status after read-repair, ownership and cover data for claim validation. | skill.md §4 |
| POL-BR-17 | **Audit:** every state change (PURCHASED, RENEWED, EXPIRED, CANCELLED) is stored in `policy_history` with actor, reason, from/to status and timestamp. | NFR-08 |
| POL-BR-18 | Events `policy.purchased`, `policy.renewed`, `policy.cancelled`, `policy.expired` are written to the outbox in the same transaction as the change. | AR-06 |
| POL-BR-19 | The `customer.deactivated` consumer is idempotent: `event_id` stored in `processed_events`; redelivery is a no-op. | AR-07, NFR-06 |
| POL-BR-20 | Concurrent modification of a policy (version mismatch) → `409 concurrent_modification`. | — |
| POL-BR-21 | **Policy wordings.** policy-service owns one versioned wording per policy type (`policy_service/wordings/<TYPE>.md`, `wording_version` e.g. `PW-COMP-2026.1`). A wording is a list of clauses `{clause_id, section, title, text, categories[], triggers[], excludes_categories[]}`; `section` ∈ COVER, EXCLUSION, CONDITION, DEDUCTIBLE. `categories` = claim categories a COVER clause pays for; `triggers` = phrases that indicate an EXCLUSION applies; `excludes_categories` = claim categories an EXCLUSION removes outright (THIRD_PARTY: all own-damage categories). Wordings are loaded and validated at start-up (duplicate ids, unknown section/category → start-up fails). | FR-CLM-07 |
| POL-BR-22 | **Clause retrieval** (`POST /internal/policy-wordings/search`, SYSTEM only): lexical BM25 ranking of the clauses **of the requested policy type only** over `title + text + triggers`; a clause whose `categories` or `excludes_categories` contain the requested claim category gets a fixed boost; clauses scoring 0 are dropped; at most `k` (1–12, default 6) passages, highest score first, ties by clause order. Deterministic for the same wording version. | FR-CLM-07, AR-11 |
| POL-BR-23 | The search query (claim narrative) is **not stored and not logged**; only `policy_type`, `category`, `k` and the number of hits are logged. | SEC-06, NFR-08 |
| POL-BR-24 | Wording version used is returned with every search so callers can record which text an assessment was based on. v1: one current version per type (policies are not pinned to the wording in force at purchase — see open questions). | audit |
| POL-BR-25 | **Wording source.** `WORDING_SOURCE=local` (default) reads the packaged files; `azure_blob` reads every `*.md` blob under `WORDING_BLOB_PREFIX` in container `WORDING_BLOB_CONTAINER` (default `policy-wordings`). Auth: `AZURE_STORAGE_CONNECTION_STRING` (dev / Azurite) or `AZURE_STORAGE_ACCOUNT_URL` + Microsoft Entra ID via `DefaultAzureCredential` (managed identity in Azure; needs the *Storage Blob Data Reader* role). Read-only: policy-service never writes to the container. Each blob is parsed and validated exactly as POL-BR-21 (one wording per policy type). | FR-CLM-07, SEC-01 |
| POL-BR-26 | **Availability & refresh.** The wording set is loaded at start-up and, for `azure_blob`, re-loaded every `WORDING_REFRESH_SECONDS` (default 300; 0 = start-up only), so an uploaded wording takes effect without a restart. A refresh that fails or yields an invalid set keeps the last good set (logged, no claim text). With `local`, an invalid file still fails start-up. With `azure_blob`, if no set has loaded yet the service still starts (policy operations are unaffected) and the search returns `503 wording_unavailable`; so does a search for a policy type missing from the loaded set. | NFR-02, BR-13 |

## Third-party tariff (illustrative, configurable in `domain/pricing.py`)

| Vehicle | Engine cc | TP premium (₹) |
|---|---|---|
| PRIVATE_CAR | ≤ 1000 | 2,094 |
| PRIVATE_CAR | 1001–1500 | 3,416 |
| PRIVATE_CAR | > 1500 | 7,897 |
| TWO_WHEELER | ≤ 75 | 538 |
| TWO_WHEELER | 76–150 | 714 |
| TWO_WHEELER | 151–350 | 1,366 |
| TWO_WHEELER | > 350 | 2,804 |

Own-damage base rate: PRIVATE_CAR 2.00 %, TWO_WHEELER 1.75 % of IDV. Age factor: 0–5 years 1.00; 6–10 → 1.10;
11–15 → 1.25; > 15 → COMPREHENSIVE refused.

**Worked example:** PRIVATE_CAR, 1197 cc, 3 years old, IDV ₹5,00,000 → TP 3,416.00; OD 10,000.00; net 13,416.00;
GST 2,414.88; **total 15,830.88**.

## Open questions
- IDV depreciation on renewal (currently the original IDV is kept) — product decision pending.
- Pro-rata refund on cancellation — out of scope v1 (no payments).
- No-Claim Bonus on renewal — roadmap (needs claim history from claim-service).
- Pin each policy to the wording version in force at purchase (needs wording history; v1 serves the current one).
- Keep wording history in Blob Storage (one blob per version) so policies can be pinned to the wording in force at purchase.
- Semantic (embedding) retrieval as an opt-in backend behind the same port once PostgreSQL/pgvector lands (M7).
