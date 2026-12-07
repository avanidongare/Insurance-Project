# document-service — Database Schema

Engine: SQLite (local) via SQLAlchemy 2.x. File: `data/document.db`. Binary content lives in the file store
(`DOCUMENT_ROOT`), never in the database.

## `documents`
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK |
| `claim_id` | VARCHAR(36) | NOT NULL, indexed |
| `customer_id` | VARCHAR(36) | NOT NULL (claim owner) |
| `uploaded_by` | VARCHAR(64) | NOT NULL |
| `doc_type` | VARCHAR(32) | NOT NULL |
| `original_filename` | VARCHAR(255) | NOT NULL (sanitised) |
| `content_type` | VARCHAR(32) | NOT NULL (detected) |
| `size_bytes` | INTEGER | NOT NULL |
| `sha256` | CHAR(64) | NOT NULL, indexed |
| `storage_key` | VARCHAR(128) | NOT NULL, UNIQUE |
| `duplicate_document` | BOOLEAN | NOT NULL |
| `validation_status` | VARCHAR(16) | CHECK IN (VALID, INVALID, PENDING, NOT_REQUIRED) |
| `detected_type` | VARCHAR(32) | NULL |
| `issues` | TEXT (JSON) | NOT NULL `[]` |
| `extracted_fields` | TEXT (JSON) | NOT NULL `{}` |
| `notes` | TEXT (JSON) | NOT NULL `[]` (manual verification notes) |
| `validated_by` | VARCHAR(64) | NULL |
| `validated_at` | DATETIME(tz) | NULL |
| `version` | INTEGER | NOT NULL (optimistic locking) |
| `created_at`, `updated_at` | DATETIME(tz) | NOT NULL |

Constraint: `UNIQUE (claim_id, sha256)` (DOC-BR-06).

## `claim_projection`
| Column | Type | Constraints |
|---|---|---|
| `claim_id` | VARCHAR(36) | PK |
| `claim_number` | VARCHAR(20) | NOT NULL |
| `customer_id` | VARCHAR(36) | NOT NULL |
| `incident_date` | DATE | NOT NULL |
| `vehicle_registration` | VARCHAR(12) | NULL |
| `injury_involved` | BOOLEAN | NOT NULL, server default false (v1.1, DOC-BR-16; additive column added at start-up) |
| `status` | VARCHAR(16) | NOT NULL |
| `updated_at` | DATETIME(tz) | NOT NULL |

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
