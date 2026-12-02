# claim-service — API Specification

| Spec version | Date | Change |
|---|---|---|
| 1.3 | 2026-12-02 | Advisory coverage check (RAG) — FR-CLM-07: CLM-BR-21…25, `coverage_assessments` table, `GET`/`POST /api/v1/claims/{id}/coverage` |
| 1.2 | 2026-12-01 | Version-aware fraud reviews: a CLEARED review only counts for the latest `assessment_version`; CONFIRMED_FRAUD is final (fraud-service FRD-BR-06) |
| 1.1 | 2026-12-01 | `vehicle_registration` snapshot added to claims and `claim.submitted` (needed by document-service RC checks) |
| 1.0 | 2026-12-01 | Initial |

Base URL (local): `http://localhost:8003`. Conventions and RFC 7807 errors: `skill.md` §5. JWTs from customer-service.
Money fields are strings with 2 decimals.

## Schemas

**ClaimResponse**

| Field | Type | Notes |
|---|---|---|
| `id`, `claim_number`, `policy_id`, `policy_number`, `customer_id` | string | |
| `status` | `SUBMITTED` \| `IN_REVIEW` \| `APPROVED` \| `REJECTED` \| `CLOSED` | |
| `incident_date` | date | |
| `incident_time` | `HH:MM` \| null | |
| `incident_location` | string | |
| `description` | string | |
| `claim_amount` | money | |
| `approved_amount` | money \| null | |
| `fir_number` | string \| null | |
| `fir_required` | bool | CLM-BR-03 |
| `fir_document_received` | bool | |
| `category`, `severity` | string \| null | AI, advisory |
| `rejection_reason`, `settlement_reference` | string \| null | |
| `submitted_at`, `updated_at` | datetime | |
| `closed_at` | datetime \| null | |
| `staff_view` | StaffView \| null | **null for customers** (CLM-BR-14) |

**StaffView** — `fraud_review_required, fraud_risk_score, fraud_risk_level, fraud_flags[], fraud_assessed_at,
fraud_review_outcome, fraud_assessment_version, fraud_reviewed_version, ai_confidence, ai_rationale, ai_prompt_version, ai_fir_recommended, late_reported,
prior_claims_12m, policy_cancelled, adjuster_id, sum_insured`.

---

## 1. Submit claim — `POST /api/v1/claims` (CUSTOMER)

| Field | Type | Constraints |
|---|---|---|
| `policy_id` | string | `^[A-Za-z0-9-]{1,36}$` |
| `incident_date` | date | CLM-BR-05 |
| `incident_time` | string \| null | `HH:MM` 24h |
| `incident_location` | string | 3–200 |
| `description` | string | 20–5000 |
| `claim_amount` | money | > 0, ≤ 1,00,00,000, 2 dp |
| `fir_number` | string \| null | 3–50, `^[A-Za-z0-9/-]+$`; required when amount > 50,000 |
| `has_witness` | bool | default false |

| Status | Body / `type` |
|---|---|
| 201 | ClaimResponse (`SUBMITTED`), `Location` header |
| 404 | `policy_not_found` |
| 409 | `duplicate_claim` |
| 422 | `policy_not_active` / `fir_required` / `claim_exceeds_sum_insured` / `incident_date_in_future` / `incident_outside_policy_period` / `validation_error` |
| 503 | `policy_service_unavailable` |

Side effect: `claim.submitted` with `data = {claim_id, claim_number, customer_id, policy_id, policy_number,
policy_type, vehicle_registration, amount, sum_insured, policy_start_date, incident_date, incident_time, reported_date, fir_number,
has_witness, prior_claims_12m, description, category, severity}`.

## 2. List claims — `GET /api/v1/claims?status=&policy_id=&customer_id=&fraud_review_required=&limit=&offset=`

CUSTOMER: own claims only (`customer_id` ignored). ADJUSTER/ADMIN: all, filterable. Newest first.
`200 {items: ClaimResponse[], total, limit, offset}` · `422 validation_error`.

## 3. Get claim — `GET /api/v1/claims/{claim_id}` (owner, ADJUSTER, ADMIN)
`200 ClaimResponse` · `404 claim_not_found`.

## 4. Claim timeline — `GET /api/v1/claims/{claim_id}/history` (owner, ADJUSTER, ADMIN)
`200 [{from_status, to_status, actor_id, reason, occurred_at}]` oldest first · `404 claim_not_found`.

## 5. Transition — `POST /api/v1/claims/{claim_id}/transitions` (ADJUSTER, ADMIN)

Request `{ "to_status": "IN_REVIEW" | "APPROVED" | "REJECTED" | "CLOSED", "reason": string | null (≤ 500),
"approved_amount": money | null, "settlement_reference": string | null (3–50) }`

| Status | Body / `type` |
|---|---|
| 200 | ClaimResponse |
| 403 | `forbidden` (CUSTOMER) |
| 404 | `claim_not_found` |
| 409 | `invalid_state_transition` / `concurrent_modification` |
| 422 | `fir_document_required` / `fraud_assessment_pending` / `fraud_review_pending` / `fraud_confirmed` / `invalid_approved_amount` / `rejection_reason_required` / `settlement_reference_required` / `validation_error` |

Side effect: `claim.status_changed {claim_id, claim_number, customer_id, from_status, to_status, reason, actor_id}`.

## 6. Coverage check — `GET /api/v1/claims/{claim_id}/coverage` (ADJUSTER, ADMIN)

Returns the stored advisory assessment (CLM-BR-25). See §7 to re-run it.

**CoverageResponse**

| Field | Type | Notes |
|---|---|---|
| `claim_id` | string | |
| `verdict` | `LIKELY_COVERED` \| `LIKELY_NOT_COVERED` \| `NEEDS_REVIEW` | advisory (BR-13) |
| `confidence` | float 0–1 | |
| `rationale` | string ≤ 500 | |
| `cited_clauses` | `[{clause_id, section, title, excerpt}]` | only clauses retrieved for this claim (CLM-BR-23); excerpt ≤ 300 chars |
| `exclusions_triggered` | string[] | clause ids, subset of `cited_clauses` |
| `evidence` | string[] | verbatim phrases from the description |
| `policy_type`, `wording_version` | string | wording the verdict is based on |
| `retrieved_clause_ids` | string[] | everything the retriever returned, in rank order (audit) |
| `ai_backend`, `prompt_version` | string | |
| `guard_violations` | string[] | |
| `assessed_at` | datetime | |

| Status | Body / `type` |
|---|---|
| 200 | CoverageResponse |
| 403 | `forbidden` (CUSTOMER) |
| 404 | `claim_not_found` · `coverage_not_assessed` (GET, nothing stored yet) |
| 503 | `coverage_check_unavailable` (POST only) |

## 7. Re-run coverage check — `POST /api/v1/claims/{claim_id}/coverage` (ADJUSTER, ADMIN)

Re-runs retrieval + agent and replaces the stored assessment (CLM-BR-25). No request body.
`200 CoverageResponse` · `403 forbidden` · `404 claim_not_found` · `503 coverage_check_unavailable` (policy-service or
agent failed, or the check is disabled; the previous assessment is kept).

## 8. Probes 🔓
`GET /health` → `200 {"status": "ok", "service": "claim-service"}` · `GET /ready` → 200 / 503.

## Consumed events (queue `claim-service.events`)

| Event | Required `data` |
|---|---|
| `fraud.assessed` | `claim_id, assessment_version (default 1), risk_score, risk_level, flags[], requires_manual_review` |
| `fraud.review_completed` | `claim_id, outcome (CLEARED|CONFIRMED_FRAUD), reviewer_id, assessment_version (default 1)` |
| `document.validated` | `document_id, claim_id, doc_type, is_valid` |
| `policy.cancelled` | `policy_id` |

## Outbound dependencies
`GET {POLICY_SERVICE_URL}/internal/policies/{policy_id}` with a SYSTEM bearer token (subject `claim-service`).
`POST {POLICY_SERVICE_URL}/internal/policy-wordings/search` (same token): coverage check retrieval (CLM-BR-21).
