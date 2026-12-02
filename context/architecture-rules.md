# Architecture Rules (non-negotiable)

| ID | Rule | Verified by |
|---|---|---|
| AR-01 | Each service owns its database. No service reads another service's tables or DB file. | review, compose volumes |
| AR-02 | Inter-service communication is REST (synchronous, max 1 hop) or events via RabbitMQ. | review |
| AR-03 | Domain layer imports nothing from FastAPI, SQLAlchemy, pika, or `api`/`infrastructure`. | `tests/unit/test_architecture_rules.py` |
| AR-04 | Application layer does not import FastAPI or SQLAlchemy. | same |
| AR-05 | `shared/` contains technical concerns only — no business rules of a specific service. | review |
| AR-06 | Events are published only through the transactional outbox. | review, integration tests |
| AR-07 | Consumers are idempotent (dedupe on `event_id`). | integration tests |
| AR-08 | All configuration via env vars, typed in a `Settings` class; no hard-coded secrets. | bandit, review |
| AR-09 | Every public endpoint is documented in `specs/api-spec.md` and appears in OpenAPI. | `tests/api-contract` |
| AR-10 | Errors are RFC 7807 problem+json with `correlation_id`. | contract tests |
| AR-11 | AI components sit behind an interface with a deterministic rule backend; their output is schema-validated and advisory only. | ai-evals |
| AR-12 | Services are independently buildable (`docker build -f services/<svc>/Dockerfile .`). | CI stage 7 |
| AR-13 | Authorisation decisions happen in the application layer using `Principal`; IDOR returns 404. | integration tests |
| AR-14 | No synchronous call in an event consumer to a service that could call back (no cycles). | review |
