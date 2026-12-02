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
