# claim-service — API Specification

| Spec version | Date | Change |
|---|---|---|
| 1.6 | 2026-12-09 | §2 Customer Support Agent `POST /api/v1/support/chat`: `ai_backend`, `503 support_unavailable`, `ai` rate-limit bucket (CLM-BR-42…45) |
| 1.5 | 2026-12-03 | Submit: `403 kyc_required`, `422 claim_exceeds_available_cover` (field error), `503 customer_service_unavailable`; §11 available cover; §12 access log (CLM-BR-37…40) |
| 1.4 | 2026-12-03 | AI claim decision recommendation — FR-CLM-08: `injury_involved`, §8 / §9 `…/decision-recommendation`, customer-service lookup (CLM-BR-29…35) |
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
| `injury_involved` | bool | CLM-BR-29 |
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
| `injury_involved` | bool | default false — someone was injured (CLM-BR-29) |

| Status | Body / `type` |
|---|---|
| 201 | ClaimResponse (`SUBMITTED`), `Location` header |
| 403 | `kyc_required` (CLM-BR-37) |
| 404 | `policy_not_found` |
| 409 | `duplicate_claim` |
| 422 | `policy_not_active` / `fir_required` / `claim_exceeds_sum_insured` / `claim_exceeds_available_cover` (with `errors[0].loc = ["body","claim_amount"]`, CLM-BR-38) / `incident_date_in_future` / `incident_outside_policy_period` / `validation_error` |
| 503 | `policy_service_unavailable` / `customer_service_unavailable` (CLM-BR-37) |

Side effect: `claim.submitted` with `data = {claim_id, claim_number, customer_id, policy_id, policy_number,
policy_type, vehicle_registration, amount, sum_insured, policy_start_date, incident_date, incident_time, reported_date, fir_number,
has_witness, injury_involved, prior_claims_12m, description, category, severity}`.

## 2. Customer Support Agent — `POST /api/v1/support/chat`

Customer, adjuster or admin asks about a claim (CLM-BR-42…45). Request `{ "question": string (3–1000), "claim_id": string | null }`.
Customers only receive facts for claims they own; without `claim_id` a customer gets their most recent claim. Staff must give
`claim_id`. The agent answers status, FIR/document, approval and settlement facts only; it never changes claim state or reveals
an unauthorized claim. Backend: `SUPPORT_AI_BACKEND` (`rules` | `llm` | `off`; unset → `AI_BACKEND`).

`200 { "answered": boolean, "answer": string, "claim_id": string | null, "status": ClaimStatus | null, "ai_backend": string | null }`
(`ai_backend`: `rules`, `rules-fallback` or the LLM provider; null when `answered = false`) ·
`404 claim_not_found` · `422 validation_error` · `503 support_unavailable` (backend `off`).

## 3. List claims — `GET /api/v1/claims?status=&policy_id=&customer_id=&fraud_review_required=&limit=&offset=`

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

## 8. Decision recommendation — `GET /api/v1/claims/{claim_id}/decision-recommendation` (ADJUSTER, ADMIN)

Returns the stored advisory recommendation (CLM-BR-34). See §9 to run it.

**DecisionRecommendationResponse**

| Field | Type | Notes |
|---|---|---|
| `claim_id` | string | |
| `recommendation` | `ACCEPT` \| `REJECT` \| `REFER` | advisory (BR-13) |
| `confidence` | float 0–1 | |
| `reasons` | `[{code, detail}]` | closed code set (CLM-BR-32) |
| `missing_information` | string[] | e.g. `FIR_DOCUMENT`, `MEDICAL_DOCUMENT`, `ACCIDENT_REPORT`, `CUSTOMER_PROFILE` |
| `rationale` | string ≤ 500 | |
| `inputs` | object | facts used: `customer {status, customer_since} \| null`, `policy {policy_type, start_date, end_date, sum_insured, policy_cancelled}`, `medical_documents[]`, `accident_reports[]`, `other_documents[]` (`{doc_type, is_valid, issues[]}`), `claim_history {total, last_12_months, rejected, confirmed_fraud}` |
| `ai_backend`, `prompt_version` | string | |
| `guard_violations` | string[] | CLM-BR-33 |
| `requested_by` | string | staff account id |
| `recommended_at` | datetime | |
| `adjuster_decision` | `APPROVED` \| `REJECTED` \| null | set by the adjuster's transition (CLM-BR-34) |
| `adjuster_agreed` | bool \| null | null for REFER or before a decision |

| Status | Body / `type` |
|---|---|
| 200 | DecisionRecommendationResponse |
| 403 | `forbidden` (CUSTOMER) |
| 404 | `claim_not_found` · `decision_not_recommended` (GET, nothing stored yet) |
| 409 | `decision_not_applicable` (POST, claim not IN_REVIEW) |
| 503 | `decision_recommendation_unavailable` (POST: agent disabled or failed; previous kept) |

## 9. Run decision recommendation — `POST /api/v1/claims/{claim_id}/decision-recommendation` (ADJUSTER, ADMIN)

Gathers the inputs of CLM-BR-31, runs the Claim Decision Agent and replaces the stored recommendation. No request
body. `200 DecisionRecommendationResponse` · `403 forbidden` · `404 claim_not_found` · `409 decision_not_applicable` ·
`503 decision_recommendation_unavailable`.

## 11. Available cover — `GET /api/v1/policies/{policy_id}/available-cover` (owner CUSTOMER, ADJUSTER, ADMIN)

| Status | Body / `type` |
|---|---|
| 200 | `{policy_id, sum_insured, approved_amount, pending_amount, available_cover, term_start, term_end}` (money as strings, CLM-BR-38/39) |
| 404 | `policy_not_found` |
| 503 | `policy_service_unavailable` |

## 12. Access log — `GET /api/v1/access-log` (ADMIN)
SEC-12 audit trail of this service, newest first. Query: `actor_id`, `resource_id`, `action`
(`read`|`create`|`update`|`delete`|`ai_input`), `since` (datetime), `limit` (1–200, default 50), `offset`.

| Status | Body / `type` |
|---|---|
| 200 | `{items: [{id, occurred_at, actor_id, actor_role, action, method, route, resource_type, resource_id, status_code, outcome, detail, correlation_id}], total, limit, offset}` |
| 401 | `not_authenticated` / `invalid_token` |
| 403 | `forbidden` (non-ADMIN) |
| 422 | `validation_error` |

## 10. Probes 🔓
`GET /health` → `200 {"status": "ok", "service": "claim-service"}` · `GET /ready` → 200 / 503.

## Consumed events (queue `claim-service.events`)

| Event | Required `data` |
|---|---|
| `fraud.assessed` | `claim_id, assessment_version (default 1), risk_score, risk_level, flags[], requires_manual_review` |
| `fraud.review_completed` | `claim_id, outcome (CLEARED|CONFIRMED_FRAUD), reviewer_id, assessment_version (default 1)` |
| `document.validated` | `document_id, claim_id, doc_type, is_valid, issues[] (default [])` — every type is recorded (CLM-BR-30) |
| `policy.cancelled` | `policy_id` |

## Outbound dependencies
`GET {POLICY_SERVICE_URL}/internal/policies/{policy_id}` with a SYSTEM bearer token (subject `claim-service`).
`POST {POLICY_SERVICE_URL}/internal/policy-wordings/search` (same token): coverage check retrieval (CLM-BR-21).
`GET {CUSTOMER_SERVICE_URL}/internal/customers/{customer_id}` (same token): customer status for the decision
recommendation (CLM-BR-31) and the KYC check at submission (CLM-BR-37).

## Security guardrails (SEC-15)

Every endpoint can also answer `413 payload_too_large`, `415 unsupported_media_type` or `429 rate_limited` (with `Retry-After`), as problem+json, before the endpoint runs. Rate-limited routes: `ai`: `POST /api/v1/claims`, `POST /api/v1/claims/{id}/coverage`, `POST /api/v1/claims/{id}/decision-recommendation`, `POST /api/v1/support/chat`. Responses carry the SEC-15 security headers.
