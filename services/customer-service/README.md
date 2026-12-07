# customer-service

Customer registration, profile management and identity (JWT issuer) for the Motor Insurance Claims Platform.

| | |
|---|---|
| Status | ✅ Complete (M1) |
| Port | 8001 |
| Specs | [`specs/`](specs/) — api-spec, business-rules, acceptance-criteria, test-scenarios, database-schema |
| Publishes | `customer.registered`, `customer.updated`, `customer.deactivated` |
| Consumes | — |

## Run locally

```bash
# from repo root
pip install -r requirements-dev.txt && pip install -e shared
export PYTHONPATH=services/customer-service
export BOOTSTRAP_ADMIN_EMAIL=admin@insurer.example.com BOOTSTRAP_ADMIN_PASSWORD='Change-Me-123'
uvicorn customer_service.main:create_app --factory --port 8001
# OpenAPI: http://localhost:8001/docs
```

## Docker

```bash
docker build -f services/customer-service/Dockerfile -t insurance/customer-service .
docker run -p 8001:8001 -e JWT_SECRET=$(openssl rand -hex 32) -v customer-data:/app/data insurance/customer-service
```

## Configuration

| Env var | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/customer.db` | |
| `JWT_SECRET` | dev value | ≥ 32 bytes; dev value refused when `ENV=production` |
| `JWT_EXPIRES_MINUTES` | 30 | 1–60 |
| `PASSWORD_HASH_ITERATIONS` | 600000 | ≥ 600000 enforced in production |
| `LOGIN_MAX_FAILED_ATTEMPTS` / `LOGIN_LOCKOUT_MINUTES` | 5 / 15 | CUS-BR-08 |
| `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` | unset | CUS-BR-15 |
| `KYC_HASH_KEY` | dev value (refused in production) | HMAC key for PAN / Aadhaar digests, ≥ 32 bytes (CUS-BR-23, SEC-14) |
| `MESSAGING_BACKEND` | `memory` | `rabbitmq` to publish to `RABBITMQ_URL` |
| `RATE_LIMIT_PER_MINUTE` / `AUTH_RATE_LIMIT_PER_MINUTE` / `AI_RATE_LIMIT_PER_MINUTE` / `MAX_REQUEST_BYTES` / `RATE_LIMIT_ENABLED` | 300 / 20 / 20 / 1 MiB / true | HTTP security guardrails (SEC-15) |

## Code layout (Clean Architecture)

```
customer_service/
├── domain/          entities.py (Account, CustomerProfile), rules.py, errors.py
├── application/     services.py (use cases), ports.py, dto.py
├── infrastructure/  orm.py, repositories.py (SqlUnitOfWork + outbox)
├── api/             routes.py, schemas.py
├── config.py
└── main.py          composition root / app factory
```

## Tests

```bash
pytest services/customer-service            # unit + integration (72 tests)
pytest tests/api-contract tests/performance  # contract + latency smoke
```

## Security notes (threat model summary)

| Threat (STRIDE) | Mitigation |
|---|---|
| Spoofing — credential stuffing | Lockout (CUS-BR-08), uniform 401 (CUS-BR-09), timing-equalised unknown-email path |
| Spoofing — forged JWT | Algorithm pinned to HS256, `iss`/`aud`/`exp` required; `alg=none` rejected (tested) |
| Tampering — mass assignment | `extra="forbid"` on request models (role/email injection tested) |
| Information disclosure — IDOR | Other customers' ids return 404 (CUS-BR-11) |
| Information disclosure — logs | JSON formatter redacts email/phone/password/token; validation errors never echo input |
| Elevation of privilege | Self-registration always CUSTOMER; staff only via ADMIN (CUS-BR-15) |
| Repudiation | Structured logs with `correlation_id`, actor ids on state changes |

Accepted risk: tokens remain valid ≤ 30 min after deactivation for other services (see business-rules.md).
