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
├── docker-compose.yml       RabbitMQ + implemented services + web UI (images: <namespace>/insurance-*)
└── .github/workflows/ci.yml Lint → Unit → Integration → Contract → AI harness → Security → Docker build + push
```

## Setup

### 1. Prerequisites
- **Python 3.12 or newer** and **git**.
- Optional: **Docker** (only for the full stack with RabbitMQ), an **Azure** subscription (only for Blob Storage
  wordings or a hosted LLM). Nothing else is needed to run the whole platform locally.

### 2. Install
```bash
git clone https://github.com/avanidongare/Insurance-Project.git
cd Insurance-Project

python -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1

pip install -r requirements-dev.txt
pip install -e shared                # the shared kernel + AI agents used by every service
```

### 3. Run the platform locally
Two terminals, both with the virtual environment active:
```bash
python scripts/run_local.py          # terminal 1: all six services on ports 8001-8006 (no Docker / RabbitMQ)
python web/server.py                 # terminal 2: web app on http://127.0.0.1:3000
```
- Open **http://127.0.0.1:3000** and sign in as the local admin: `admin@insurer.example.com` / `Admin-Pass-123`
  (demo credentials for local runs only; change them with `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD`).
- Register a customer, buy a policy, make a claim; then open the claim as admin to see triage, fraud and the
  **Policy coverage** panel.
- Data lives in `./data/local` (SQLite). `python scripts/run_local.py --reset` starts from scratch.
- Each service has Swagger UI at `http://127.0.0.1:800N/docs` (8001 customer … 8006 notification).

Out of the box everything runs offline: policy wordings come from the packaged files and every AI component uses
its deterministic rules backend.

### 4. Optional: Azure Blob Storage and a hosted LLM for the coverage check (RAG)
Settings go in a `.env` file in the project root, which `run_local.py` and `docker compose` both read. **Never
commit `.env`** (it is git-ignored).
```bash
cp .env.example .env                 # Windows: copy .env.example .env
```
Fill in only what you use; blank values keep the defaults.

**Generation (claim-service)** — choose one:

| Use | Set in `.env` | Install |
|---|---|---|
| GPT-4o (or another Azure OpenAI deployment) in Microsoft Foundry | `COVERAGE_AI_BACKEND=llm`, `COVERAGE_AI_PROVIDER=azure_openai`, `COVERAGE_AI_MODEL=<deployment name>`, `AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com/`, `AZURE_OPENAI_API_KEY=<key>` | `pip install -e "shared[azure-openai]"` |
| Claude in Microsoft Foundry | `COVERAGE_AI_BACKEND=llm`, `COVERAGE_AI_PROVIDER=foundry`, `ANTHROPIC_FOUNDRY_RESOURCE=<resource>`, `ANTHROPIC_FOUNDRY_API_KEY=<key>`, `COVERAGE_AI_MODEL=<deployment name, default claude-opus-5-5>` | `pip install -e "shared[foundry]"` |
| Claude API | `COVERAGE_AI_BACKEND=llm`, `ANTHROPIC_API_KEY=<key>` | `pip install -e "shared[claude]"` |

Leave the API key blank to sign in with Microsoft Entra ID instead (`az login` locally, managed identity in Azure).
Only the coverage check uses the LLM; the other agents stay on `AI_BACKEND` (default `rules`).

**Retrieval (policy-service)** — policy wordings from Azure Blob Storage:
```bash
pip install -e "shared[azure-blob]"
# in .env: WORDING_SOURCE=azure_blob and either
#   AZURE_STORAGE_ACCOUNT_URL=https://<account>.blob.core.windows.net   (Entra ID; role Storage Blob Data Reader)
#   AZURE_STORAGE_CONNECTION_STRING=...                                  (account key; dev only)
python scripts/upload_wordings.py    # validates the wording files, then uploads them to container policy-wordings
```
policy-service re-reads the container every 5 minutes, so an uploaded wording goes live without a restart.

Restart `run_local.py` after editing `.env`; it prints which settings it loaded (names only, never values).

### 5. Run the full stack with Docker
Put a shared `JWT_SECRET` (>= 32 bytes, e.g. `python -c "import secrets; print(secrets.token_hex(32))"`) in `.env`,
then:
```bash
docker compose up -d --build     # RabbitMQ + six services + web UI, one container each
docker compose ps                # every container should become "healthy"
```
Open the UI (including the **Policy assistant** chatbot) at http://localhost:3000. The `web` container proxies to the
services by their compose hostnames (`<SERVICE>_SERVICE_URL`). RabbitMQ's management UI uses host port `15672` by
default; if another local stack already uses it, set `RABBITMQ_MANAGEMENT_PORT` (for example, `15673`).

### 5b. Publish the images to Docker Hub and deploy them
Every image is named `<namespace>/insurance-<service>:<tag>` (seven images: six services + `insurance-web`).
```bash
docker login -u <dockerhub-user>                                     # password = a Docker Hub access token
python scripts/docker_publish.py --namespace <dockerhub-user> --push  # build, tag (:latest + :<git-sha>), push
# deploy on any Docker host from the registry (no source needed besides docker-compose.yml and .env):
#   DOCKERHUB_NAMESPACE=<dockerhub-user> IMAGE_TAG=latest in .env, then
docker compose pull && docker compose up -d
```
Images hold no secrets: `JWT_SECRET`, API keys and storage credentials are passed at run time from `.env`.

**CI/CD (GitHub Actions, `.github/workflows/ci.yml` job 7).** Every run builds the seven images, scans them with
trivy and smoke-tests them. Once every earlier gate passes, they are pushed to Docker Hub:

| Trigger | Tags pushed |
|---|---|
| push to `main` | `latest`, `sha-<commit>` |
| push of tag `v1.2.3` | `1.2.3`, `1.2`, `sha-<commit>` |
| manual run (*Run workflow*, `publish_images` ticked) | `<branch>`, `sha-<commit>` |
| pull request | built, scanned and tested only, never pushed |

One-time setup, in GitHub → *Settings → Secrets and variables → Actions*:
- secret `DOCKERHUB_USERNAME`: your Docker Hub user
- secret `DOCKERHUB_TOKEN`: a Docker Hub access token with *Read & Write* scope
- variable `DOCKERHUB_NAMESPACE` (recommended): the user or organisation to push to. Without it the username secret
  is used, and GitHub then masks the image names in the logs as `***`.

### 6. Tests and quality gates
```bash
pytest                                   # all tests (offline, no API keys needed)
python scripts/run_ai_evals.py           # AI eval summary (rules backends)
python scripts/run_quality_gates.py      # CI stages 1-6 locally: lint, unit, integration, contract, AI evals, security
```
The same stages run on every push in GitHub Actions (`.github/workflows/ci.yml`).

### Troubleshooting
| Symptom | Fix |
|---|---|
| `ModuleNotFoundError: insurance_shared` / `insurance_ai` | `pip install -e shared` inside the active virtual environment |
| claim-service fails at start-up after enabling an LLM | Install the matching extra (table in step 4); check the endpoint and deployment name in `.env` |
| Coverage panel says the check is unavailable | policy-service is down or the LLM call failed; claims are still accepted — use **Re-run** once it is back |
| Policy coverage search returns 503 `wording_unavailable` | Blob Storage not reachable or empty: check `.env`, then run `python scripts/upload_wordings.py` |
| Port already in use | Stop the previous `run_local.py` / `web/server.py` (Ctrl+C) |

## Key business rules (see `context/business-context.md`)
Claims require an **ACTIVE** policy · claims **> ₹50,000 require an FIR** · a **cancelled policy cannot be
renewed** · **fraud review** above a **configurable** threshold · AI recommends, adjusters decide.
