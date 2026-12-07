# policy-service — Database Schema

Engine: SQLite (local) via SQLAlchemy 2.x; portable to PostgreSQL. File: `data/policy.db`.
Money columns `NUMERIC(12,2)`.

## `quotes`
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK |
| `customer_id` | VARCHAR(36) | NOT NULL, indexed |
| `policy_type` | VARCHAR(16) | CHECK IN (`COMPREHENSIVE`,`THIRD_PARTY`) |
| `registration_number` | VARCHAR(12) | NOT NULL |
| `vehicle_type` | VARCHAR(16) | NOT NULL |
| `make`, `model` | VARCHAR(50) | NOT NULL |
| `manufacture_year` | INTEGER | NOT NULL |
| `engine_cc` | INTEGER | NOT NULL |
| `idv` | NUMERIC(12,2) | NULL |
| `sum_insured` | NUMERIC(12,2) | NOT NULL |
| `tp_premium`, `od_premium`, `net_premium`, `gst`, `total_premium` | NUMERIC(12,2) | NOT NULL |
| `valid_until` | DATETIME(tz) | NOT NULL |
| `used_at` | DATETIME(tz) | NULL |
| `policy_id` | VARCHAR(36) | NULL |
| `created_at` | DATETIME(tz) | NOT NULL |

## `policies`
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK |
| `policy_number` | VARCHAR(20) | NOT NULL, UNIQUE |
| `customer_id` | VARCHAR(36) | NOT NULL |
| `quote_id` | VARCHAR(36) | NOT NULL, UNIQUE (POL-BR-05) |
| `policy_type` | VARCHAR(16) | NOT NULL |
| `status` | VARCHAR(16) | CHECK IN (`ACTIVE`,`EXPIRED`,`CANCELLED`) |
| vehicle columns | as `quotes` | |
| `idv` | NUMERIC(12,2) | NULL |
| `sum_insured` | NUMERIC(12,2) | NOT NULL |
| premium columns | NUMERIC(12,2) | current term |
| `inception_date`, `start_date`, `end_date` | DATE | NOT NULL |
| `term_number` | INTEGER | NOT NULL default 1 |
| `cancelled_at` | DATETIME(tz) | NULL |
| `cancellation_reason` | VARCHAR(500) | NULL |
| `version` | INTEGER | NOT NULL (optimistic locking, POL-BR-20) |
| `created_at`, `updated_at` | DATETIME(tz) | NOT NULL |

Indexes: `ix_policies_customer_created (customer_id, created_at)`, `ix_policies_status_end (status, end_date)`
(sweep), `ix_policies_registration_status (registration_number, status)` (POL-BR-07).

## `policy_history`
| Column | Type | Constraints |
|---|---|---|
| `id` | INTEGER | PK autoincrement |
| `policy_id` | VARCHAR(36) | FK → policies.id, indexed |
| `action` | VARCHAR(16) | PURCHASED \| RENEWED \| EXPIRED \| CANCELLED |
| `from_status` | VARCHAR(16) | NULL for PURCHASED |
| `to_status` | VARCHAR(16) | NOT NULL |
| `actor_id` | VARCHAR(64) | NOT NULL (`system` for sweeps) |
| `reason` | VARCHAR(500) | NULL |
| `occurred_at` | DATETIME(tz) | NOT NULL |

## `deactivated_customers` (projection of `customer.deactivated`)
| Column | Type | Constraints |
|---|---|---|
| `customer_id` | VARCHAR(36) | PK |
| `deactivated_at` | DATETIME(tz) | NOT NULL |

## `processed_events` (consumer idempotency, POL-BR-19)
| Column | Type | Constraints |
|---|---|---|
| `event_id` | VARCHAR(36) | PK |
| `event_type` | VARCHAR(100) | NOT NULL |
| `processed_at` | DATETIME(tz) | NOT NULL |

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

## `outbox_events`
Shared shape — see customer-service `database-schema.md`.

## Policy wordings (not in the database)
Wordings are versioned source files shipped with the service (`policy_service/wordings/*.md`, POL-BR-21), loaded
into an in-memory index at start-up. No table: they change only with a release, and the version string is returned
with every search (POL-BR-24).
