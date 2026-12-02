# Architecture

Source of truth: [`skill.md`](../skill.md). This document explains *how* the platform is structured.

## 1. System context

```mermaid
flowchart LR
    Customer((Customer)) -->|HTTPS / JWT| GW[API Gateway / Ingress]
    Adjuster((Adjuster)) -->|HTTPS / JWT| GW
    GW --> CUS[customer-service :8001]
    GW --> POL[policy-service :8002]
    GW --> CLM[claim-service :8003]
    GW --> DOC[document-service :8004]
    GW --> FRD[fraud-service :8005]
    GW --> NOT[notification-service :8006]
    CLM -. "GET /internal/policies/{id}<br/>POST /internal/policy-wordings/search" .-> POL
    CUS & POL & CLM & DOC & FRD -->|publish| MQ[(RabbitMQ\ninsurance.events)]
    MQ -->|consume| POL & CLM & DOC & FRD & NOT
    DOC --> FS[(Local file store)]
    FRD & CLM & DOC -.optional.-> LLM[Claude API]
    POL -."WORDING_SOURCE=azure_blob".-> BLOB[(Azure Blob Storage
policy-wordings)]
    CLM -."COVERAGE_AI_PROVIDER=foundry".-> FDY[Claude in Microsoft Foundry]
```

The gateway is out of scope locally; each service is reachable on its own port.

## 2. Service internals — Clean Architecture

Every service uses the same four layers. Dependencies point **inwards only**.

```
services/<name>/<package>/
├── domain/          # Entities, value objects, enums, domain errors, pure business rules. No FastAPI, no SQLAlchemy.
├── application/     # Use cases (services), ports (repository / publisher interfaces), DTOs.
├── infrastructure/  # SQLAlchemy models + repositories, outbox, messaging adapters, file storage.
└── api/             # FastAPI routers, request/response schemas, dependency wiring, error mapping.
main.py              # App factory: config, logging, middleware, lifespan, routers.
```

| Layer | May import | Must not import |
|---|---|---|
| domain | stdlib, `insurance_shared.errors` | application, infrastructure, api, FastAPI, SQLAlchemy |
| application | domain, ports | infrastructure, api, FastAPI |
| infrastructure | domain, application ports, SQLAlchemy, pika | api |
| api | everything above | — |

Enforced by `tests/unit/test_architecture_rules.py` (import-graph test).

## 3. Shared kernel (`shared/`)

A small, versioned, pip-installable library — **technical** concerns only, never business logic:

| Module | Responsibility |
|---|---|
| `insurance_shared.config` | `BaseServiceSettings` (env-driven, 12-factor) |
| `insurance_shared.logging` | JSON formatter, PII redaction, correlation-id contextvar |
| `insurance_shared.middleware` | Correlation-id + request logging middleware |
| `insurance_shared.security` | JWT issue/verify, PBKDF2 password hashing, `Principal`, FastAPI auth dependencies |
| `insurance_shared.errors` | Domain error hierarchy + RFC 7807 exception handlers |
| `insurance_shared.messaging` | Event envelope, `EventPublisher` port, in-memory bus, RabbitMQ adapter, outbox relay |
| `insurance_shared.db` | SQLAlchemy engine/session factory, `Base`, outbox model |
| `insurance_ai` | AI agents (classification, fraud, document validation), backends, eval metrics |

## 4. Cross-cutting decisions (ADR summary)

| ADR | Decision | Rationale |
|---|---|---|
| ADR-001 | Database-per-service, SQLite locally | Independent deployability; zero-setup dev. |
| ADR-002 | Transactional outbox for events | Avoid dual-write inconsistency between DB and broker. |
| ADR-003 | customer-service is the JWT issuer (HS256 local) | Simplicity; roadmap → RS256 + JWKS so verifiers don't hold the signing key. |
| ADR-004 | RFC 7807 errors everywhere | Uniform client handling, contract-testable. |
| ADR-005 | AI behind ports with deterministic rule backend | CI runs offline and deterministic; LLM is opt-in. AI recommends, humans decide. |
| ADR-006 | IDOR → 404 | Do not disclose existence of other customers' resources. |
| ADR-007 | Money as `Decimal` | No floating-point rounding in financial data. |

## 5. Deployment view

- One Docker image per service (`services/<name>/Dockerfile`, build context = repo root so `shared/` is included).
- `docker-compose.yml` runs RabbitMQ + implemented services with per-service volumes for SQLite and documents.
- Configuration exclusively via environment variables (see each service's `README`/`config.py`).
- Health: `GET /health` (liveness, no dependencies) and `GET /ready` (DB reachable).
