# Motor Insurance Platform Architecture

This diagram shows the implemented runtime architecture, service ownership, synchronous
dependencies, event flows, storage, AI components, and deployment topology.

![Motor insurance platform architecture](architecture-diagram.png)

Source: [`architecture-diagram.mmd`](architecture-diagram.mmd)

## Component view

### Entry points

- **Customer, adjuster, and administrator** use the vanilla JavaScript SPA at local port `3000`.
- The SPA uses the FastAPI same-origin proxy on `/svc/<service>/api/v1/...`.
- The proxy forwards only public `/api/v1/` routes and never exposes `/internal/*`.
- The documented production API gateway or ingress is not implemented by the local compose stack.

### Domain services

| Service | Responsibility | Data owned | Port |
|---|---|---|---|
| customer-service | Customer profiles, credentials, JWT issuance and identity administration | `customer.db` | 8001 |
| policy-service | Quotes, purchases, renewals, cancellations, expiry and policy-wording retrieval | `policy.db` | 8002 |
| claim-service | Claim submission, lifecycle, adjudication, classification and coverage advisory | `claim.db` | 8003 |
| document-service | Document upload metadata, download, file storage and validation | `document.db`, document files | 8004 |
| fraud-service | Claim/fraud scoring, reassessment and staff review outcomes | `fraud.db` | 8005 |
| notification-service | Event-driven email, SMS and in-app notification records | `notification.db` | 8006 |

### Synchronous integration

Only claim-to-policy calls are synchronous:

- `GET /internal/policies/{id}` verifies policy existence, owner and `ACTIVE` status.
- `POST /internal/policy-wordings/search` retrieves cited clauses for the coverage RAG check.
- Both are limited to one service hop; coverage-search failure is non-blocking.

All other cross-service integration is event-driven.

### Event backbone

RabbitMQ uses the durable topic exchange `insurance.events`. The routing key is the event type.
Each service publishes from a transactional outbox; a relay publishes outbox records and marks them
published, preventing a database-and-message dual-write gap. Consumers maintain `processed_events`
by `event_id` for idempotency and retry failed deliveries to `insurance.events.dlq` after three attempts.

Key event chains:

- Customer lifecycle → policy cancellation state, notifications.
- Policy lifecycle → notifications and claim cancellation handling.
- Claim submission → fraud assessment, document checklist and notification.
- Document upload/validation → fraud reassessment and claim evidence status.
- Fraud assessment/review → claim hold/release and notifications.
- Claim status transition → document checklist updates and customer notifications.

### AI and decision boundaries

The shared `insurance_ai` package contains four agents:

- Claim classification: category and severity on claim submission.
- Coverage check: policy-wording BM25 retrieval plus clause-cited advisory.
- Document validation: document type and mandatory-field checks.
- Fraud detection: explainable score and risk flags.

The default `rules` backend is deterministic and offline. A Claude backend is opt-in. AI output
advises or triages; adjusters make the final approval, rejection and fraud decisions.

### Data and isolation

Each service owns a separate SQLite database locally. No shared tables exist. The local database
names are `customer.db`, `policy.db`, `claim.db`, `document.db`, `fraud.db` and
`notification.db`. Document binaries are stored separately from document metadata. Docker
compose uses a named volume for each service.

SQLite is an implementation choice for local development. Services are Postgres-ready and keep
domain data isolated behind repositories.

### Cross-cutting technical kernel

`insurance_shared` supplies configuration, JSON structured logging, PII redaction, correlation
IDs, JWT/PBKDF2 security, RFC 7807 errors, SQLAlchemy helpers and RabbitMQ/in-memory messaging.
Every service follows Clean Architecture:

```text
api -> application -> domain
          |
   infrastructure
```

Dependencies point inward. Domain code has no FastAPI or SQLAlchemy imports; infrastructure
implements application ports and adapts databases, HTTP and messaging.

### Deployment and operations

- One Docker image per service, built from the repository root.
- RabbitMQ has a management endpoint and health check.
- Services expose `/health` for liveness and `/ready` for database readiness.
- Configuration is environment-driven.
- Each service has independent restartability and a per-service volume.
- JSON logs propagate `correlation_id` across HTTP and event flows.
