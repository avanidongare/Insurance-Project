# customer-service — Database Schema

Engine: SQLite (local) via SQLAlchemy 2.x; portable to PostgreSQL. File: `data/customer.db`.

## `accounts`
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK, UUIDv4 |
| `email` | VARCHAR(254) | NOT NULL, **UNIQUE**, stored lower-case (CUS-BR-01) |
| `password_hash` | VARCHAR(255) | NOT NULL, `pbkdf2_sha256$<iter>$<salt_b64>$<hash_b64>` |
| `role` | VARCHAR(16) | NOT NULL, CHECK IN (`CUSTOMER`,`ADJUSTER`,`ADMIN`) |
| `status` | VARCHAR(16) | NOT NULL, CHECK IN (`ACTIVE`,`DEACTIVATED`), default `ACTIVE` |
| `display_name` | VARCHAR(100) | NOT NULL |
| `failed_login_attempts` | INTEGER | NOT NULL default 0 |
| `locked_until` | DATETIME(tz) | NULL |
| `last_login_at` | DATETIME(tz) | NULL |
| `created_at` / `updated_at` | DATETIME(tz) | NOT NULL |

Indexes: `ux_accounts_email` (unique), `ix_accounts_role_status`.

## `customer_profiles`
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK, FK → `accounts.id` ON DELETE RESTRICT |
| `full_name` | VARCHAR(100) | NOT NULL |
| `phone` | VARCHAR(13) | NOT NULL (`+91XXXXXXXXXX`) |
| `date_of_birth` | DATE | NOT NULL |
| `address_line1` | VARCHAR(200) | NOT NULL |
| `address_line2` | VARCHAR(200) | NULL |
| `city` | VARCHAR(100) | NOT NULL |
| `state` | VARCHAR(100) | NOT NULL |
| `pincode` | CHAR(6) | NOT NULL |
| `version` | INTEGER | NOT NULL default 1 (optimistic locking) |
| `created_at` / `updated_at` | DATETIME(tz) | NOT NULL |

Index: `ix_customer_profiles_created_at`.

## `customer_kyc` (CUS-BR-21…24, SEC-14)
| Column | Type | Constraints |
|---|---|---|
| `customer_id` | VARCHAR(36) | PK, FK → `customer_profiles.id` |
| `status` | VARCHAR(12) | NOT NULL, `NOT_STARTED` \| `VERIFIED` \| `FAILED` |
| `pan_last4` | CHAR(4) | NULL |
| `aadhaar_last4` | CHAR(4) | NULL |
| `pan_digest` | CHAR(64) | NULL, HMAC-SHA256 hex; unique among VERIFIED (checked in the use case) |
| `aadhaar_digest` | CHAR(64) | NULL, as above |
| `failure_reasons` | VARCHAR(200) | NULL, comma-separated codes of the last failed attempt |
| `failed_attempts` | INTEGER | NOT NULL default 0 (within the current 24 h window) |
| `first_failed_at` | DATETIME(tz) | NULL, start of the window |
| `verified_at` | DATETIME(tz) | NULL |
| `updated_at` | DATETIME(tz) | NOT NULL |

Indexes: `ix_customer_kyc_pan_digest`, `ix_customer_kyc_aadhaar_digest`. Full PAN / Aadhaar numbers are never stored.
A customer without a row is `NOT_STARTED`.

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

## `outbox_events` (shared shape, every publishing service)
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK (= `event_id`) |
| `event_type` | VARCHAR(100) | NOT NULL |
| `payload` | TEXT | NOT NULL, JSON envelope |
| `created_at` | DATETIME(tz) | NOT NULL |
| `published_at` | DATETIME(tz) | NULL until relayed |
| `attempts` | INTEGER | NOT NULL default 0 |

Index: `ix_outbox_unpublished (published_at, created_at)`.

## Retention
Accounts are never hard-deleted by the API (CUS-BR-13 deactivation). Published outbox rows older than 7 days
may be purged by a maintenance job (roadmap).
