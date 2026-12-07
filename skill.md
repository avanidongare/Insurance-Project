# skill.md — Motor Insurance Claims Management Platform

> **Status:** Living specification. This is the root artifact of Specification-Driven Development (SDD) for this
> repository. Every service spec (`services/*/specs/`) must trace back to a section in this document.
>
> **Flow:** Specification → Architecture → Context → Agents → Implementation → Testing → Evaluation → Deployment

---

## 1. Business Overview

A digital-first **motor insurance** platform (Indian market, amounts in INR ₹) that lets retail customers:

| Capability | Owner service |
|---|---|
| Register and manage a profile | customer-service |
| Purchase policies, view active policies, renew/cancel | policy-service |
| Submit claims, track claim status | claim-service |
| Upload claim documents (FIR, licence, RC, photos, invoices) | document-service |
| Fraud analysis of claims | fraud-service |
| Receive notifications (email / SMS / in-app) | notification-service |

**Actors**

| Role | Description |
|---|---|
| `CUSTOMER` | Policyholder. Can only see and act on their own data. |
| `ADJUSTER` | Claims handler. Reviews, approves, rejects claims. |
| `ADMIN` | Platform operator. User administration, configuration. |
| `SYSTEM` | Service-to-service identity (internal JWT). |

**Business goals:** claim submission < 5 minutes, automated triage of ≥ 70 % of claims, fraud leakage reduction,
full audit trail of every state change.

---

## 2. Functional Requirements

IDs are referenced by service specs, tests and commit messages.

### Customer (FR-CUS)
- **FR-CUS-01** Customer self-registration (name, email, phone, DOB, address, password).
- **FR-CUS-02** Login with email + password, receive a JWT access token.
- **FR-CUS-03** View and update own profile (email is immutable after registration).
- **FR-CUS-04** Change password (requires current password).
- **FR-CUS-05** Admin/adjuster can look up a customer; admin can list customers and deactivate accounts.
- **FR-CUS-06** KYC: a customer verifies their identity with PAN, Aadhaar, the name on the ID and date of birth.
  Verification is automatic (format, checksum and match with the profile; no external registry in v1). Buying or
  renewing a policy and submitting a claim require **VERIFIED** KYC.

### Policy (FR-POL)
- **FR-POL-01** Get a quote for a vehicle (make, model, year, registration no., IDV).
- **FR-POL-02** Purchase a policy (COMPREHENSIVE or THIRD_PARTY), term 12 months.
- **FR-POL-03** View own policies, filter by status.
- **FR-POL-04** Renew a policy (ACTIVE within 30 days of expiry, or EXPIRED within 90-day grace).
- **FR-POL-05** Cancel a policy. **A cancelled policy can never be renewed.**
- **FR-POL-06** Scheduled expiry: ACTIVE → EXPIRED after `end_date`.
- **FR-POL-07** Policy assistant: customers and staff ask questions about a policy's wording in a chat and get
  answers grounded in, and citing, the retrieved clauses (RAG). Advisory only — it never decides a claim (BR-13).

### Claim (FR-CLM)
- **FR-CLM-01** Submit a claim against an **ACTIVE** policy owned by the customer.
- **FR-CLM-02** Claims with amount **> ₹50,000 require an FIR** (police report) number and FIR document before approval.
- **FR-CLM-03** Track claim status and history (timeline of transitions).
- **FR-CLM-04** Adjuster transitions: SUBMITTED → IN_REVIEW → APPROVED / REJECTED → CLOSED.
- **FR-CLM-05** Claims above the configurable fraud threshold must have a completed fraud review before APPROVED.
- **FR-CLM-06** AI claim classification (category + severity) on submission.
- **FR-CLM-07** AI coverage check (RAG): on submission, retrieve the relevant policy-wording clauses from
  policy-service and give adjusters an advisory, clause-cited verdict (covered / not covered / needs review).
- **FR-CLM-08** AI claim decision recommendation: for a claim in review, an AI agent weighs the customer's account
  status, the policy, medical documentation (injury claims), the customer's previous claim history and the accident
  report, and recommends **ACCEPT / REJECT / REFER** with reasons. Advisory only — the adjuster confirms or
  overrides it through the normal transition, and agreement is recorded (BR-13).
- **FR-CLM-09** Available cover: a customer can claim at most the policy's **remaining cover** for the current term
  (sum insured − approved amounts − amounts of claims still open). The claim form shows the limit on the amount
  field and flags a larger amount as the customer types; the API enforces the same limit.

### Document (FR-DOC)
- **FR-DOC-01** Upload documents to a claim (PDF/JPEG/PNG, ≤ 10 MB).
- **FR-DOC-02** List / download documents of a claim (owner, adjuster).
- **FR-DOC-03** AI document validation (type detection, mandatory-field checks).

### Fraud (FR-FRD)
- **FR-FRD-01** Score every claim (0–100) with explainable rule flags.
- **FR-FRD-02** Flag `requires_manual_review` when amount > threshold or score ≥ risk threshold.
- **FR-FRD-03** Adjuster records the fraud review outcome (CLEARED / CONFIRMED_FRAUD).

### Notification (FR-NOT)
- **FR-NOT-01** Consume domain events and notify the customer (email/SMS/in-app — local adapters log only).
- **FR-NOT-02** Customer can list own in-app notifications and mark them read.

---

## 3. Non-Functional Requirements

| ID | Category | Requirement |
|---|---|---|
| NFR-01 | Performance | p95 latency < 300 ms for CRUD endpoints at 50 RPS per service (local SQLite excluded from SLO). |
| NFR-02 | Availability | Each service independently deployable & restartable; no synchronous call chain deeper than 1 hop. |
| NFR-03 | Scalability | Stateless services; state in DB / file store / broker only. |
| NFR-04 | Security | OWASP ASVS L2 controls; JWT auth; PII masked in logs. |
| NFR-05 | Observability | Structured JSON logs with `correlation_id`; `/health` and `/ready` per service. |
| NFR-06 | Reliability | At-least-once event delivery via transactional outbox; idempotent consumers keyed on `event_id`. |
| NFR-07 | Maintainability | Clean Architecture layering; ruff clean; ≥ 85 % line coverage on domain + application layers. |
| NFR-08 | Auditability | Every state transition persisted with actor, timestamp, reason. |
| NFR-09 | Portability | Python 3.12, Docker images < 250 MB, config via env vars (12-factor). |
| NFR-10 | AI quality | AI components gated by eval harness thresholds (see §12). |

---

## 4. Service Boundaries

Each service owns its data (database-per-service) and exposes it only via REST or events. No shared tables.

| Service | Port | Owns | Publishes | Consumes |
|---|---|---|---|---|
| customer-service | 8001 | customers, credentials, identity (JWT issuer) | `customer.registered`, `customer.updated`, `customer.deactivated` | — |
| policy-service | 8002 | policies, quotes, vehicles | `policy.purchased`, `policy.renewed`, `policy.cancelled`, `policy.expired` | `customer.deactivated` |
| claim-service | 8003 | claims, claim history | `claim.submitted`, `claim.status_changed` | `fraud.assessed`, `document.validated`, `policy.cancelled` |
| document-service | 8004 | document metadata, file store | `document.uploaded`, `document.validated` | `claim.submitted`, `claim.status_changed` |
| fraud-service | 8005 | fraud assessments, reviews | `fraud.assessed`, `fraud.review_completed` | `claim.submitted`, `document.uploaded` |
| notification-service | 8006 | notifications, delivery log | — | `customer.*`, `policy.*`, `claim.*`, `fraud.review_completed` |

**Synchronous dependencies (1 hop max):** claim-service → policy-service `GET /internal/policies/{id}` to verify
ACTIVE status and ownership at submission time, and `POST /internal/policy-wordings/search` to retrieve policy
clauses for the advisory coverage check (FR-CLM-07; failure never blocks submission). Everything else is asynchronous.

---

## 5. API Contracts

Conventions (all services):

- Base path `/api/v1`; JSON; `snake_case` fields; ISO-8601 UTC timestamps.
- Money: `Decimal` serialised as a string with 2 decimals (`"55000.00"`); currency INR implied. Never float.
- IDs are UUIDv4 strings.
- Auth: `Authorization: Bearer <JWT>` except public endpoints marked 🔓.
- Errors: RFC 7807 `application/problem+json` — `{type, title, status, detail, instance, correlation_id, errors?}`.
- Pagination: `?limit=` (1–100, default 20) & `?offset=`; response `{items, total, limit, offset}`.
- Correlation: `X-Correlation-ID` request header echoed back (generated if absent).

| Service | Method & Path | Auth | Purpose |
|---|---|---|---|
| customer | `POST /api/v1/customers` | 🔓 | Register |
| customer | `POST /api/v1/auth/token` | 🔓 | Login → JWT |
| customer | `GET /api/v1/customers/me` · `PATCH /api/v1/customers/me` | CUSTOMER | Own profile |
| customer | `POST /api/v1/customers/me/password` | CUSTOMER | Change password |
| customer | `GET /api/v1/customers/{id}` | self/ADJUSTER/ADMIN | Lookup |
| customer | `GET /api/v1/customers` · `POST /api/v1/customers/{id}/deactivate` | ADMIN | Admin |
| policy | `POST /api/v1/quotes` · `POST /api/v1/policies` | CUSTOMER | Quote, purchase |
| policy | `GET /api/v1/policies?status=` · `GET /api/v1/policies/{id}` | owner/ADJUSTER | View |
| policy | `POST /api/v1/policies/{id}/renew` · `POST /api/v1/policies/{id}/cancel` | owner | Lifecycle |
| policy | `GET /api/v1/policies/{id}/history` | owner/ADJUSTER | Audit timeline (NFR-08) |
| policy | `POST /api/v1/assistant/chat` | CUSTOMER/ADJUSTER/ADMIN | Policy assistant chatbot (FR-POL-07) |
| policy | `GET /internal/policies/{id}` | SYSTEM | Claim validation |
| policy | `POST /internal/jobs/expire-policies` | SYSTEM/ADMIN | Expiry sweep (FR-POL-06) |
| claim | `POST /api/v1/claims` · `GET /api/v1/claims` · `GET /api/v1/claims/{id}` | owner/ADJUSTER | Submit, track |
| claim | `POST /api/v1/claims/{id}/transitions` | ADJUSTER | Status change |
| claim | `GET /api/v1/claims/{id}/history` | owner/ADJUSTER | Timeline |
| document | `POST /api/v1/claims/{claim_id}/documents` (multipart) · `GET .../documents` · `GET /api/v1/documents/{id}/content` | owner/ADJUSTER | Files |
| fraud | `GET /api/v1/fraud/assessments` (queue) · `GET /api/v1/fraud/assessments/{claim_id}` · `POST /api/v1/fraud/assessments/{claim_id}/review` | ADJUSTER | Fraud |
| notification | `GET /api/v1/notifications` · `POST /api/v1/notifications/{id}/read` | CUSTOMER | Inbox |
| all | `GET /health` · `GET /ready` | 🔓 | Probes |

Detailed contracts live in `services/<svc>/specs/api-spec.md`; the generated OpenAPI document must match them
(enforced by `tests/api-contract`).

---

## 6. Database Strategy

- **Database-per-service.** Local: SQLite file per service (`./data/<service>.db`), via SQLAlchemy 2.x ORM.
  Production target: PostgreSQL — only `DATABASE_URL` changes; no SQLite-specific SQL allowed.
- Schema in `services/<svc>/specs/database-schema.md`; tables created on startup locally
  (Alembic migrations required before a production rollout — roadmap item).
- Every table: `id` (UUID string PK), `created_at`, `updated_at` (UTC). Soft-delete via status, never hard delete PII
  without a retention job.
- Optimistic concurrency via `version` column on aggregates with state machines (policy, claim).
- **Transactional outbox** table `outbox_events` in every publishing service; a relay publishes to RabbitMQ.
- Money stored as `NUMERIC(12,2)`; never float.

## 7. Document Storage Strategy

- `LocalFileStorage` adapter behind a `DocumentStorage` port (swap for S3/Azure Blob later).
- Layout: `${DOCUMENT_ROOT}/<claim_id>/<document_id>.<ext>`; original file name kept only in metadata.
- Server-generated names (no user-controlled paths → no path traversal); resolved path must stay under root.
- Allow-list MIME by **magic bytes**, not extension: PDF `%PDF`, JPEG `FF D8 FF`, PNG `89 50 4E 47`.
- Max 10 MB; SHA-256 checksum stored for integrity and duplicate detection (fraud signal).
- Files are never served from a static path; downloads go through an authorised endpoint.

## 8. Security Requirements

| ID | Control |
|---|---|
| SEC-01 | JWT HS256 (local) / RS256 (prod) with `iss`, `aud`, `sub`, `role`, `exp` (≤ 30 min), `iat`, `jti`. Secret from env, ≥ 32 bytes; service refuses to start in `ENV=production` with the dev default. |
| SEC-02 | Passwords: PBKDF2-HMAC-SHA256, per-user 16-byte salt, ≥ 600 000 iterations in production; constant-time compare. |
| SEC-03 | Password policy: ≥ 10 chars, upper, lower, digit. Account lockout: 5 failures → 15 min lock. |
| SEC-04 | Authorisation in the application layer: customers only access own resources (IDOR prevention → 404, not 403, for other customers' resources). |
| SEC-05 | Input validation with Pydantic (strict types, length limits, regex for phone/PIN/registration). |
| SEC-06 | No PII (email, phone, PAN, DOB) or secrets in logs — redaction filter in shared logging. |
| SEC-07 | Uniform login error message (no user enumeration). |
| SEC-08 | Upload hardening per §7. |
| SEC-09 | Dependency & code scanning in CI (`pip-audit`, `bandit`), container scan (`trivy`). |
| SEC-10 | Containers run as non-root; no secrets baked into images. |
| SEC-11 | AI components: prompts treat claim text as untrusted data (prompt-injection guard), outputs schema-validated, never auto-approve or auto-reject a claim. |
| SEC-12 | **Access audit.** Every request to `/api/v1/*` and `/internal/*` of every service — reads included — is recorded in that service's `access_audit_log`: time, actor id and role (from the verified token, else null), method, route template, resource type and id (from the path), status code, outcome (`allowed`; `denied` for 401/403/404/429; `error` for other 4xx/5xx) and correlation id. Each time a record's data is sent to an external LLM the service records `action = ai_input`, `actor_id = ai:<agent>`, the resource and the provider/model (outcome `allowed`; a prompt blocked by AI-GUARD-01 is recorded with outcome `denied` and `blocked:<reason>` in `detail`, and is never sent). Ids only: no bodies, no PII. A failed audit write never fails the request (error log instead). ADMIN reads the log with `GET /api/v1/access-log` on each service. |
| SEC-13 | **AI guardrails** (AI-GUARD-01, §12): prompt templates validated at load; every LLM prompt validated (personal data redacted, prompt-injection attempts blocked, size capped) before it leaves the platform; every LLM response validated (schema, no personal data, URLs, markup or prompt leakage) before it is used; a blocked prompt or rejected response falls back to the rules backend. |
| SEC-14 | **KYC data** (FR-CUS-06): full PAN and Aadhaar numbers are never stored or logged — only PAN last 4, Aadhaar last 4 and keyed HMAC-SHA256 digests (`KYC_HASH_KEY`) used to stop one identity verifying two accounts. |
| SEC-15 | **HTTP security guardrails** (every service, `insurance_shared.http_guard`; each service lists its own `auth` and `ai` routes). (a) **Headers** on every response: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`; on `/api/v1/*` and `/internal/*` also `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` and `Cache-Control: no-store` unless the endpoint sets its own; `Strict-Transport-Security: max-age=31536000; includeSubDomains` when `ENV` is `staging` or `production`; no `Server` header. (b) **Body size:** a body over `MAX_REQUEST_BYTES` (default 1 MiB; document-service 11 MiB) → `413 payload_too_large` before the endpoint runs. (c) **Media type:** `POST`/`PUT`/`PATCH` with a body to `/api/v1/*` or `/internal/*` must be `application/json` (document upload: also form data) → else `415 unsupported_media_type`. (d) **Rate limits** (sliding 60 s window, per instance): every `/api/v1/*` request per caller — verified token subject, else client IP — `RATE_LIMIT_PER_MINUTE` (default 300); `auth` routes (login, registration) per client IP `AUTH_RATE_LIMIT_PER_MINUTE` (default 20); `ai` routes (anything that sends data to an LLM or verifies identity: claim submission, coverage and decision re-runs, KYC submission, document upload) per caller `AI_RATE_LIMIT_PER_MINUTE` (default 20). Over a limit → `429 rate_limited` with `Retry-After` (seconds). SYSTEM tokens, `/internal/*` and `/health` are exempt; `X-Forwarded-For` is not trusted. `RATE_LIMIT_ENABLED=false` (load tests only) is refused in production. Blocked requests are still recorded by SEC-12. |

## 9. Event Flows

Exchange `insurance.events` (topic, durable). Routing key = `event_type`. Envelope:

```json
{
  "event_id": "uuid", "event_type": "claim.submitted", "event_version": 1,
  "occurred_at": "2026-12-01T10:00:00Z", "source": "claim-service",
  "correlation_id": "uuid", "data": { }
}
```

Key flows (sequence diagrams in `docs/event-flow.md`):

1. **Registration:** customer.registered → notification (welcome). KYC: customer.kyc_verified (audit trail; no
   consumer in v1 — policy- and claim-service check KYC synchronously, POL-BR-27, CLM-BR-37).
2. **Purchase:** policy.purchased → notification.
3. **Claim submission:** claim.submitted → fraud-service (assess) & document-service (expect docs) & notification.
   fraud.assessed → claim-service (attach risk, set `fraud_review_required`).
4. **Adjudication:** claim.status_changed → notification.
5. **Cancellation:** policy.cancelled → claim-service (flag open claims).

Delivery is at-least-once; consumers deduplicate on `event_id` (`processed_events` table). Poison messages go to
`insurance.events.dlq` after 3 attempts.

## 10. Logging Standards

- JSON lines to stdout, one event per line. Mandatory fields:
  `timestamp, level, service, logger, message, correlation_id, environment`.
- Request log on completion: `http_method, path, status_code, duration_ms, client_ip`.
- Domain log on every state change: `event` (e.g. `claim.transitioned`), entity ids, `from_status`, `to_status`, `actor_id`.
- Levels: `DEBUG` dev only; `INFO` business events; `WARNING` rejected business rule / auth failure;
  `ERROR` unexpected exceptions (with stack trace).
- PII redaction (SEC-06) is enforced by the shared formatter, not by callers.

## 11. Testing Standards

| Layer | Location | Tooling | Gate |
|---|---|---|---|
| Unit | `services/*/tests/unit`, `tests/unit` | pytest | domain/business rules 100 % of spec'd rules |
| Integration | `services/*/tests/integration`, `tests/integration` | pytest + FastAPI TestClient + temp SQLite + in-memory bus | all acceptance criteria |
| API contract | `tests/api-contract` | pytest, OpenAPI diff vs spec | no undocumented / missing endpoints |
| AI evals | `tests/ai-evals` | pytest harness, Promptfoo, DeepEval | thresholds §12 |
| Performance | `tests/performance` | pytest latency smoke (+ optional Locust) | p95 < budget |

Rules: every acceptance criterion `AC-*` maps to at least one test (test docstring cites the ID); tests are
hermetic (no network, temp dirs); Arrange-Act-Assert; no sleeps.

## 12. AI Components

| Component | Purpose | Backend | Output (schema-validated) |
|---|---|---|---|
| Claim Classification Agent | Categorise claim + severity | Rule engine (default) / LLM per AI-PROV-01 (Claude or Azure OpenAI GPT-4o) | `category, severity, fir_required, confidence, rationale, evidence[]` |
| Fraud Detection Agent | Risk score + explainable flags | Rule engine (default) / LLM per AI-PROV-01; factual flags always from code (FRD-BR-13) | `risk_score, risk_level, flags[], requires_manual_review, rationale` |
| Document Validation Agent | Doc type detection, mandatory field checks | Rule engine (default) / LLM per AI-PROV-01 (field extraction only) | `is_valid, detected_type, extracted_fields, issues[]` |
| Claim Decision Agent | ACCEPT / REJECT / REFER recommendation from customer status, policy, medical documents, claim history, accident report, fraud and coverage results | Rule engine (default) / LLM per AI-PROV-01 via `DECISION_AI_BACKEND`; LLM bounded by the rules (CLM-BR-33) | `recommendation, confidence, reasons[], missing_information[], rationale` |
| Policy Assistant Agent (RAG chatbot) | Answers customer / staff questions about the policy wording, citing clauses | BM25 retrieval in policy-service + rule engine (default, extractive) / LLM per AI-PROV-01 via `ASSISTANT_AI_BACKEND`; grounding + no-decision guard, rules fallback (POL-BR-30…35) | `answer, answered, cited_clauses[]` |
| Coverage Check Agent (RAG) | Clause-cited coverage verdict from retrieved policy wording | BM25 retrieval in policy-service + rule engine (default) / LLM via its own `COVERAGE_AI_BACKEND` (CLM-BR-26) | `verdict, confidence, cited_clauses[], exclusions_triggered[], evidence[], rationale` |

Principles: deterministic rule baseline always available (CI runs offline); LLM is an optional, pluggable backend
(`AI_BACKEND=rules|llm`, `claude` accepted as an alias of `llm`); **AI never takes the final decision** — it recommends, the adjuster decides.

**AI-PROV-01 — LLM provider (all agents).** With an LLM backend every agent gets its client from one shared factory:
`AI_PROVIDER` = `anthropic` (default, Claude API, `ANTHROPIC_API_KEY`), `foundry` (Claude in Microsoft Foundry, as
CLM-BR-27) or `azure_openai` (an Azure OpenAI chat deployment in Microsoft Foundry, e.g. GPT-4o, as CLM-BR-28:
`AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` or Entra ID, `OPENAI_API_VERSION`). `AI_MODEL` is the model, or the
**deployment name** for Foundry / Azure OpenAI (required for `azure_openai`). Per call: timeout
`AI_LLM_TIMEOUT_SECONDS` (default 15 s) and at most 1 SDK retry. Output is schema-constrained and validated as before;
each agent's guards apply unchanged. The response metadata records the provider that answered (`azure_openai` for
Azure OpenAI, `claude` otherwise), the served model, tokens and cost (prices in `MODEL_PRICING_USD_PER_MTOK`; dated
model versions such as `gpt-4o-2024-11-20` are priced by their family). Per-component overrides that exist stay
(`COVERAGE_AI_*`, `DECISION_AI_BACKEND`); `COVERAGE_AI_PROVIDER` unset → `AI_PROVIDER`. An LLM failure (network,
timeout, refusal, invalid output) never loses the result: each service falls back to the rules backend (CLM-BR-13,
CLM-BR-24, CLM-BR-36, DOC-BR-18, FRD-BR-04).

**AI-GUARD-01 — Guardrails around every LLM call (SEC-13).** The AI-PROV-01 factory returns, and services wrap any
client they build themselves in, `insurance_ai.guardrails.GuardedLLMClient`:

1. **Prompt-template validation** at load (`load_prompt`): `prompt_version` is `<name>-vMAJOR.MINOR.PATCH`; system
   and user blocks are non-empty; the system block says the tagged input is untrusted; the user template's
   placeholders parse. A bad template fails start-up (`PromptTemplateInvalid`).
2. **Prompt validation** per call, on the untrusted blocks (`wrap_untrusted`): control characters removed; personal
   data redacted before it leaves the platform (email, Indian mobile number, PAN, Aadhaar, payment-card number →
   `[REDACTED_<KIND>]`); prompt-injection patterns (instruction override, role or system-prompt manipulation,
   delimiter escape, output steering) → the call is **not made** (`PromptRejected`, `prompt_injection_suspected`);
   a prompt over `AI_MAX_PROMPT_CHARS` (default 60 000) → `prompt_too_large`.
3. **Response validation**: the output is re-validated against the agent's schema; every string is ≤ 4 000
   characters and free of personal data, URLs, HTML/script markup and prompt-leak markers (untrusted-block tags,
   "system prompt") → else `LLMOutputRejected` (`schema_invalid`, `field_too_long`, `pii_in_output`,
   `url_in_output`, `markup_in_output`, `prompt_leak`).

`PromptRejected` and `LLMOutputRejected` are refusals, so each service's existing fallback answers with the rules
backend. Every call logs one `ai guardrail` line (schema, outcome, reason, redaction counts — never the text). The
agents' own guards (grounding, CLM-BR-33, FRD-BR-13 …) still run after this layer.

Eval gates (rule backend, CI):

| Metric | Classification | Fraud | Document | Coverage (RAG) | Decision | Assistant (RAG chat) |
|---|---|---|---|---|---|---|
| Accuracy | ≥ 0.85 | ≥ 0.85 | ≥ 0.90 | ≥ 0.85 (verdict) | ≥ 0.90 (recommendation) | ≥ 0.85 (answered + required citations) |
| Precision (positive / macro) | ≥ 0.80 | ≥ 0.80 | ≥ 0.90 | ≥ 0.80 (macro) | ≥ 0.90 (macro); REJECT precision 1.0 | ≥ 0.80 (citation precision) |
| Retrieval recall@k (expected clauses retrieved) | — | — | — | ≥ 0.90 | — | ≥ 0.90 |
| p95 latency | < 50 ms | < 50 ms | < 50 ms | < 50 ms (retrieval + verdict) | < 50 ms | < 50 ms (retrieval + answer) |
| Hallucination rate (ungrounded evidence / uncited clause) | 0 | 0 | 0 | 0 | 0 (unsupported reason) | 0 (uncited clause) |
| Regression failures vs baseline | 0 | 0 | 0 | 0 | 0 | 0 |
| Cost per 1k cases (rules) | $0 | $0 | $0 | $0 | $0 | $0 |

Measured on the rule backend (2026-12-01): classification accuracy 0.96 / macro-precision 0.96; fraud accuracy
0.90 / precision 1.00 / recall 0.78; document accuracy 1.00 / precision 1.00. Coverage check (2026-12-02, end to end with
BM25 retrieval, k = 6): verdict accuracy 0.96 / macro-precision 0.97, retrieval recall 1.00 (CV-025 paraphrased
drink-driving is a known lexical miss — the case for an embedding retriever in M7). Known misses are kept in the datasets
and recorded in `tests/ai-evals/baseline.json` (CC-026 paraphrased theft; FD-004, FD-020 sub-threshold frauds).
LLM cost is tracked per call (`metadata.cost_usd`, `claude-opus-5-5` at $4 / $20 per MTok in/out).

## 13. Project Roadmap

| Milestone | Scope | Status |
|---|---|---|
| M0 | skill.md, docs, context, agents, harness skeleton, CI | ✅ |
| M1 | customer-service (spec → impl → tests → Docker) | ✅ |
| M1-AI | Classification / Fraud / Document agents + eval harness | ✅ |
| M2 | policy-service | ✅ |
| M3 | claim-service (+ classification agent integration) | ✅ |
| M4 | document-service (+ document validation agent) | ✅ |
| M5 | fraud-service (+ fraud agent) | ✅ |
| M6 | notification-service | ✅ |
| M7 | docker-compose E2E, Alembic, RS256 / JWKS, PostgreSQL | ⏳ next |
