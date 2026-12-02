# notification-service — Database Schema

Engine: SQLite (local) via SQLAlchemy 2.x. File: `data/notification.db`. No outbox (the service publishes nothing).

## `notifications`
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK (UUIDv4) |
| `customer_id` | VARCHAR(36) | NOT NULL |
| `source_event_id` | VARCHAR(36) | NOT NULL, UNIQUE (NOT-BR-03) |
| `event_type` | VARCHAR(100) | NOT NULL |
| `template` | VARCHAR(48) | NOT NULL |
| `title` | VARCHAR(200) | NOT NULL |
| `body` | VARCHAR(1000) | NOT NULL |
| `reference_type` | VARCHAR(16) | CHECK IN (CUSTOMER, POLICY, CLAIM) |
| `reference_id` | VARCHAR(36) | NOT NULL |
| `in_app` | BOOLEAN | NOT NULL |
| `read_at` | DATETIME(tz) | NULL |
| `event_occurred_at` | DATETIME(tz) | NOT NULL |
| `created_at`, `updated_at` | DATETIME(tz) | NOT NULL |

Indexes: `ix_notifications_inbox (customer_id, in_app, created_at)`.

## `deliveries` (append-only audit, NFR-08)
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK |
| `notification_id` | VARCHAR(36) | NOT NULL, indexed |
| `channel` | VARCHAR(8) | CHECK IN (EMAIL, SMS, IN_APP) |
| `status` | VARCHAR(8) | CHECK IN (SENT, SKIPPED, FAILED) |
| `reason` | VARCHAR(64) | NULL (`no_contact`, `recipient_inactive`, `sender_error`) |
| `provider` | VARCHAR(32) | NOT NULL (`log`, `inbox`, `none`) |
| `attempted_at`, `created_at`, `updated_at` | DATETIME(tz) | NOT NULL |

Unique: `(notification_id, channel)`.

## `recipients` (projection of customer-service, NOT-BR-05)
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK = `customer_id` |
| `email` | VARCHAR(254) | NULL — PII, never logged |
| `phone` | VARCHAR(20) | NULL — not published in v1 |
| `active` | BOOLEAN | NOT NULL |
| `created_at`, `updated_at` | DATETIME(tz) | NOT NULL |

## `claim_refs` (projection of claim-service, NOT-BR-10)
| Column | Type | Constraints |
|---|---|---|
| `id` | VARCHAR(36) | PK = `claim_id` |
| `customer_id` | VARCHAR(36) | NOT NULL |
| `claim_number` | VARCHAR(20) | NOT NULL |
| `created_at`, `updated_at` | DATETIME(tz) | NOT NULL |

## `processed_events` (AR-07)
`event_id` VARCHAR(36) PK · `event_type` VARCHAR(100) · `processed_at` DATETIME(tz).

## Retention
Notifications and deliveries are kept for audit. Recipient email is PII: a retention/erasure job is a roadmap item
(M7), consistent with skill.md §6 ("never hard delete PII without a retention job").
