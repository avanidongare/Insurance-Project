# claim-service — Database Schema

Engine: SQLite (local) via SQLAlchemy 2.x; portable to PostgreSQL. File: `data/claim.db`. Money `NUMERIC(12,2)`.

## `claims`
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK |
| `claim_number` | VARCHAR(20) | UNIQUE |
| `customer_id` | VARCHAR(36) | NOT NULL |
| `policy_id`, `policy_number` | VARCHAR(36) / VARCHAR(20) | NOT NULL |
| `policy_type` | VARCHAR(16) | NOT NULL |
| `policy_start_date`, `policy_end_date` | DATE | snapshot at submission |
| `sum_insured` | NUMERIC(12,2) | snapshot at submission |
| `vehicle_registration` | VARCHAR(12) | snapshot at submission (v1.1) |
| `incident_date` | DATE | NOT NULL |
| `incident_time` | VARCHAR(5) | NULL |
| `incident_location` | VARCHAR(200) | NOT NULL |
| `description` | TEXT | NOT NULL |
| `claim_amount` | NUMERIC(12,2) | NOT NULL, > 0 |
| `approved_amount` | NUMERIC(12,2) | NULL |
| `fir_number` | VARCHAR(50) | NULL |
| `has_witness` | BOOLEAN | NOT NULL |
| `injury_involved` | BOOLEAN | NOT NULL, server default false (v1.7, CLM-BR-29; added to existing databases at start-up — additive column) |
| `reported_date` | DATE | NOT NULL |
| `late_reported` | BOOLEAN | NOT NULL |
| `prior_claims_12m` | INTEGER | NOT NULL |
| `status` | VARCHAR(16) | CHECK IN (SUBMITTED, IN_REVIEW, APPROVED, REJECTED, CLOSED) |
| `fir_required`, `fir_document_received` | BOOLEAN | NOT NULL |
| `category`, `severity` | VARCHAR(32) / VARCHAR(8) | NULL (AI) |
| `ai_confidence` | FLOAT | NULL (a score, not money) |
| `ai_rationale` | VARCHAR(500) | NULL |
| `ai_prompt_version` | VARCHAR(64) | NULL |
| `ai_fir_recommended` | BOOLEAN | NULL |
| `fraud_review_required` | BOOLEAN | NOT NULL |
| `fraud_risk_score` | INTEGER | NULL |
| `fraud_risk_level` | VARCHAR(8) | NULL |
| `fraud_flags` | TEXT (JSON array) | NOT NULL default `[]` |
| `fraud_assessed_at` | DATETIME(tz) | NULL |
| `fraud_review_outcome` | VARCHAR(16) | NULL (CLEARED / CONFIRMED_FRAUD) |
| `fraud_assessment_version` | INTEGER | NULL — latest `assessment_version` received (v1.2) |
| `fraud_reviewed_version` | INTEGER | NULL — version the latest review applies to (v1.2) |
| `fraud_confirmed` | BOOLEAN | NOT NULL — any CONFIRMED_FRAUD ever received (final) (v1.2) |
| `policy_cancelled` | BOOLEAN | NOT NULL |
| `adjuster_id` | VARCHAR(64) | NULL |
| `rejection_reason` | VARCHAR(500) | NULL |
| `settlement_reference` | VARCHAR(50) | NULL |
| `closed_at` | DATETIME(tz) | NULL |
| `version` | INTEGER | NOT NULL (optimistic locking) |
| `created_at`, `updated_at` | DATETIME(tz) | NOT NULL |

Indexes: `ix_claims_customer_created (customer_id, created_at)`, `ix_claims_policy_incident (policy_id, incident_date)`
(CLM-BR-07), `ix_claims_status_created (status, created_at)`.

## `claim_history`
`id` INTEGER PK · `claim_id` FK → claims.id (indexed) · `from_status` NULL for submission · `to_status` · `actor_id` ·
`reason` VARCHAR(500) NULL · `occurred_at` DATETIME(tz).

## `coverage_assessments` (v1.3, CLM-BR-21)
A separate table, not columns on `claims`, so re-running the check never bumps the claim's optimistic-lock version
and existing databases gain it through `create_all` without a migration.

| Column | Type | Constraints |
|---|---|---|
| `claim_id` | VARCHAR(36) | PK, FK → claims.id |
| `verdict` | VARCHAR(24) | CHECK IN (LIKELY_COVERED, LIKELY_NOT_COVERED, NEEDS_REVIEW) |
| `confidence` | FLOAT | NOT NULL |
| `rationale` | VARCHAR(500) | NOT NULL |
| `cited_clauses` | TEXT (JSON array of `{clause_id, section, title, excerpt}`) | NOT NULL |
| `exclusions_triggered`, `evidence`, `retrieved_clause_ids`, `guard_violations` | TEXT (JSON array) | NOT NULL |
| `policy_type` | VARCHAR(16) | NOT NULL |
| `wording_version` | VARCHAR(32) | NOT NULL |
| `ai_backend` | VARCHAR(16) | NOT NULL |
| `prompt_version` | VARCHAR(64) | NOT NULL |
| `assessed_at` | DATETIME(tz) | NOT NULL |

## `claim_documents` (v1.7, CLM-BR-30)
Projection of `document.validated` events — validation outcomes only, never document contents.

| Column | Type | Constraints |
|---|---|---|
| `document_id` | VARCHAR(36) | PK |
| `claim_id` | VARCHAR(36) | FK → claims.id, indexed |
| `doc_type` | VARCHAR(32) | NOT NULL |
| `is_valid` | BOOLEAN | NOT NULL |
| `issues` | TEXT (JSON array of issue codes) | NOT NULL |
| `validated_at` | DATETIME(tz) | NOT NULL (event `occurred_at`) |

## `decision_recommendations` (v1.7, CLM-BR-34)
Separate table (like `coverage_assessments`): re-runs never touch the claim's version column.

| Column | Type | Constraints |
|---|---|---|
| `claim_id` | VARCHAR(36) | PK, FK → claims.id |
| `recommendation` | VARCHAR(8) | CHECK IN (ACCEPT, REJECT, REFER) |
| `confidence` | FLOAT | NOT NULL |
| `reasons` | TEXT (JSON array of `{code, detail}`) | NOT NULL |
| `missing_information` | TEXT (JSON array) | NOT NULL |
| `rationale` | VARCHAR(500) | NOT NULL |
| `inputs` | TEXT (JSON object, CLM-BR-31 facts — no personal identifiers) | NOT NULL |
| `ai_backend` | VARCHAR(16) | NOT NULL |
| `prompt_version` | VARCHAR(64) | NOT NULL |
| `guard_violations` | TEXT (JSON array) | NOT NULL |
| `requested_by` | VARCHAR(64) | NOT NULL |
| `recommended_at` | DATETIME(tz) | NOT NULL |
| `adjuster_decision` | VARCHAR(16) | NULL (APPROVED / REJECTED) |
| `adjuster_agreed` | BOOLEAN | NULL |
| `decided_at` | DATETIME(tz) | NULL |

## `access_audit_log` (SEC-12; same shape in every service)
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK |
| `occurred_at` | DATETIME(tz) | NOT NULL |
| `actor_id` | VARCHAR(64) | NULL (unauthenticated) — account id, or `ai:<agent>` for `ai_input` |
| `actor_role` | VARCHAR(16) | NULL — `CUSTOMER`, `ADJUSTER`, `ADMIN`, `SYSTEM`, `AI` |
| `action` | VARCHAR(16) | NOT NULL — `read`, `create`, `update`, `delete`, `ai_input` |
| `method` | VARCHAR(8) | NULL — HTTP method (null for `ai_input`) |
| `route` | VARCHAR(200) | NULL — route template, e.g. `/api/v1/claims/{claim_id}` |
| `resource_type` | VARCHAR(40) | NULL — e.g. `claim`, `customer`, `document` |
| `resource_id` | VARCHAR(64) | NULL — id taken from the path |
| `status_code` | INTEGER | NULL |
| `outcome` | VARCHAR(8) | NOT NULL — `allowed`, `denied`, `error` |
| `detail` | VARCHAR(200) | NULL — `ai_input`: provider and model; never request or response bodies |
| `correlation_id` | VARCHAR(64) | NULL |

Indexes: `ix_access_audit_occurred_at`, `ix_access_audit_actor (actor_id, occurred_at)`,
`ix_access_audit_resource (resource_id, occurred_at)`.

## `processed_events`, `outbox_events`
Shared shapes (see policy-service / customer-service schemas).
