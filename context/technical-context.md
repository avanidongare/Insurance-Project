# Technical Context

| Concern | Choice | Notes |
|---|---|---|
| Language | Python 3.12 | Type hints everywhere; `from __future__ import annotations` not needed. |
| Web | FastAPI + Uvicorn | One app per service, app factory `create_app(settings)`. |
| Validation | Pydantic v2 | `model_config = ConfigDict(extra="forbid")` on request models. |
| ORM | SQLAlchemy 2.x (typed `Mapped[]`) | Sync sessions; SQLite locally, Postgres-ready. |
| DB | SQLite per service | `DATABASE_URL=sqlite:///./data/<svc>.db`; tests use a temp file. |
| Messaging | RabbitMQ via `pika` | Topic exchange `insurance.events`; `MESSAGING_BACKEND=memory` in tests. |
| Files | Local filesystem | `DOCUMENT_ROOT`; adapter interface for cloud storage. |
| Auth | JWT (PyJWT) | HS256 locally; claims `iss/aud/sub/role/exp/iat/jti`. |
| Passwords | PBKDF2-HMAC-SHA256 (stdlib) | `PASSWORD_HASH_ITERATIONS` (600k prod, low value in tests). |
| Logging | stdlib `logging` + JSON formatter | `insurance_shared.logging.configure_logging`. |
| Testing | pytest, FastAPI TestClient | `pytest --import-mode=importlib`. |
| Lint | ruff | Config in root `pyproject.toml`. |
| Security scan | bandit, pip-audit, trivy | CI stage 6. |
| AI | `insurance_ai` package | `AI_BACKEND=rules` (default) or `claude` (`ANTHROPIC_API_KEY`, model `claude-opus-5-5`). |
| AI evals | pytest harness, Promptfoo, DeepEval | `tests/ai-evals`. |
| Containers | Docker, `python:3.12-slim`, non-root | Build context = repo root. |
| CI | GitHub Actions | `.github/workflows/ci.yml`. |

## Repository layout
```
insurance-platform/
├── skill.md                     # root specification
├── .claude/                     # context.md + agent definitions
├── docs/                        # architecture, service map, event flow
├── context/                     # domain + technical context for agents
├── shared/                      # insurance_shared + insurance_ai (pip install -e shared)
├── services/<svc>/
│   ├── specs/                   # api-spec, business-rules, acceptance-criteria, test-scenarios, database-schema
│   ├── <svc_pkg>/               # domain / application / infrastructure / api
│   ├── tests/unit, tests/integration
│   ├── Dockerfile, requirements.txt, README.md
├── tests/                       # unit, integration, api-contract, ai-evals, performance (cross-cutting)
└── scripts/                     # dev tooling
```

## Environment variables (common)
| Var | Default (dev) | Purpose |
|---|---|---|
| `ENV` | `development` | `production` enables strict checks |
| `SERVICE_NAME` | per service | log field |
| `LOG_LEVEL` | `INFO` | |
| `DATABASE_URL` | `sqlite:///./data/<svc>.db` | |
| `JWT_SECRET` | dev value (rejected in prod) | ≥ 32 bytes |
| `JWT_ISSUER` / `JWT_AUDIENCE` | `insurance-platform` / `insurance-api` | |
| `JWT_EXPIRES_MINUTES` | `30` | |
| `MESSAGING_BACKEND` | `memory` | `rabbitmq` in compose |
| `RABBITMQ_URL` | `amqp://guest:guest@localhost:5672/%2F` | |
