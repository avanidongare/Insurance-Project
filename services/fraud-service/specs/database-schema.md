# fraud-service — Database Schema

Engine: SQLite (local) via SQLAlchemy 2.x. File: `data/fraud.db`.

## `assessments` (current state, one row per claim)
| Column | Type | Constraints |
|---|---|---|
| `claim_id` | VARCHAR(36) | PK |
| `claim_number` | VARCHAR(20) | NOT NULL |
| `customer_id` | VARCHAR(36) | NOT NULL |
| `facts` | TEXT (JSON) | NOT NULL — trusted claim facts from `claim.submitted` (for re-assessment) |
| `assessment_version` | INTEGER | NOT NULL |
| `risk_score` | INTEGER | NOT NULL, 0–100 |
| `risk_level` | VARCHAR(8) | NOT NULL |
| `flags` | TEXT (JSON `[{code, weight, reason}]`) | NOT NULL |
| `requires_manual_review` | BOOLEAN | NOT NULL |
| `rationale` | VARCHAR(600) | NOT NULL |
| `backend`, `prompt_version` | VARCHAR(32) / VARCHAR(64) | NOT NULL |
| `duplicate_document` | BOOLEAN | NOT NULL |
| `review_status` | VARCHAR(16) | CHECK IN (NOT_REQUIRED, PENDING, COMPLETED) |
| `review_outcome` | VARCHAR(16) | NULL |
| `reviewed_by` | VARCHAR(64) | NULL |
| `review_notes` | VARCHAR(1000) | NULL |
| `reviewed_at` | DATETIME(tz) | NULL |
| `reviewed_version` | INTEGER | NULL |
| `row_version` | INTEGER | NOT NULL (optimistic locking) |
| `created_at`, `updated_at` | DATETIME(tz) | NOT NULL |

Indexes: `ix_assessments_queue (review_status, risk_score)`.

## `assessment_versions` (append-only audit)
| Column | Type |
|---|---|
| `id` | INTEGER PK |
| `claim_id` | VARCHAR(36), indexed |
| `assessment_version` | INTEGER (UNIQUE with claim_id) |
| `trigger` | VARCHAR(32) — CLAIM_SUBMITTED / DUPLICATE_DOCUMENT |
| `risk_score`, `risk_level`, `flags` (JSON), `requires_manual_review` | as above |
| `backend`, `prompt_version` | VARCHAR |
| `latency_ms`, `cost_usd` | FLOAT |
| `guard_violations` | TEXT (JSON) |
| `assessed_at` | DATETIME(tz) |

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
Shared shapes.
