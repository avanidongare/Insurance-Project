# Motor Insurance Claims Management Platform

Specification-Driven Development (SDD) reference implementation:
**Specification → Architecture → Context → Agents → Implementation → Testing → Evaluation → Deployment.**

Start with [`skill.md`](skill.md) (root specification), then [`.claude/context.md`](.claude/context.md).

## Status

| Phase | Deliverable | Status |
|---|---|---|
| 1 Architecture | `skill.md`, `docs/architecture.md`, `docs/service-map.md`, `docs/event-flow.md` | ✅ |
| 2 Claude Code agents | `.claude/context.md`, `.claude/agents/*.md` (6 subagents), `CLAUDE.md` | ✅ |
| 3 Context engineering | `context/*.md` (business, domain, technical, standards, architecture rules, glossary) | ✅ |
| 4 Harness engineering | `tests/{unit,integration,api-contract,ai-evals,performance}` | ✅ |
| 5 Project structure | this repository | ✅ |
| 6 Services | **customer-service ✅** · **policy-service ✅** · **claim-service ✅** · **document-service ✅** · **fraud-service ✅** · **notification-service ✅** | 6 / 6 |
| 7 AI components | Claim Classification, Fraud Detection, Document Validation, Coverage Check (RAG: wordings in local files or Azure Blob Storage; generation by rules, Claude (Claude API or Microsoft Foundry) or an Azure OpenAI deployment such as GPT-4o) (`shared/insurance_ai/`) | ✅ |
| 8 Quality gates | `.github/workflows/ci.yml` (7 stages), `scripts/run_quality_gates.py` | ✅ |

All six services are implemented. Next is M7: docker-compose E2E, Alembic migrations, RS256/JWKS and PostgreSQL (`skill.md` §13).

## Layout

```
insurance-platform/
├── skill.md                 root specification (FR/NFR/SEC/BR IDs, contracts, roadmap)
├── CLAUDE.md                instructions every Claude Code session loads
├── .claude/                 context.md + agents/ (architect, specification-engineer, backend-engineer,
│                            qa-engineer, security-engineer, fraud-ai-engineer)
├── docs/                    architecture, service map, event flow (Mermaid)
├── context/                 business rules, domain model, technical context, standards, glossary
├── shared/
│   ├── insurance_shared/    config, JSON logging + PII redaction, RFC 7807 errors, JWT/PBKDF2,
│   │                        outbox + RabbitMQ publisher, SQLAlchemy helpers
│   └── insurance_ai/        4 agents, each with agent.md, prompt.md, evaluation-dataset.json, agent.py;
│                            retrieval.py (BM25) for the RAG coverage check
├── services/
│   ├── customer-service/    specs/ (5 files) → domain / application / infrastructure / api → tests → Dockerfile
│   ├── policy-service/      same structure; consumes customer.deactivated, serves /internal/policies and the
│                            policy-wording clause search (wordings/*.md) for claims
│   ├── claim-service/       lifecycle + approval guards; calls policy-service; AI triage; consumes fraud/doc events
│   ├── document-service/    uploads (magic-byte checks), file store, AI validation, adjuster verification
│   ├── fraud-service/       scoring + versioned re-assessment, staff-only review queue (BR-04)
│   └── notification-service/ event-driven email/SMS/in-app notifications + customer inbox
├── tests/                   cross-cutting: unit (shared + architecture rules), integration (event flow),
│                            api-contract (OpenAPI ⇔ api-spec.md), ai-evals (pytest, Promptfoo, DeepEval),
│                            performance (latency smoke + Locust)
├── scripts/                 quality gates, AI evals, baseline, Promptfoo export, OpenAPI export
├── web/                     SPA front end (vanilla JS, no build) + same-origin proxy to the services (server.py)
├── docker-compose.yml       RabbitMQ + implemented services
└── .github/workflows/ci.yml Lint → Unit → Integration → Contract → AI harness → Security → Docker
```

## Quick start

```bash
pip install -r requirements-dev.txt && pip install -e shared
pytest                                   # all tests
python scripts/run_ai_evals.py           # AI eval summary
python scripts/run_quality_gates.py      # CI stages 1-6 locally (--docker for stage 7)

# run the whole platform locally (no Docker/RabbitMQ): 6 services on ports 8001-8006, events wired in-process
python scripts/run_local.py            # --reset wipes ./data/local; Swagger UI at http://127.0.0.1:800N/docs
# settings (e.g. Claude in Microsoft Foundry for the coverage check): fill in .env (see .env.example)

# web front end (needs the platform above running): http://127.0.0.1:3000
python web/server.py                     # customer portal + staff workspace; sign in as the local admin to add adjusters

# full stack
JWT_SECRET=$(openssl rand -hex 32) docker compose up --build
```

## Key business rules (see `context/business-context.md`)
Claims require an **ACTIVE** policy · claims **> ₹50,000 require an FIR** · a **cancelled policy cannot be
renewed** · **fraud review** above a **configurable** threshold · AI recommends, adjusters decide.
