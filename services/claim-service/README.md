# claim-service

Claim submission, AI triage, adjudication lifecycle and tracking for the Motor Insurance Claims Platform.

| | |
|---|---|
| Status | ✅ Complete (M3) |
| Port | 8003 |
| Specs | [`specs/`](specs/) — api-spec, business-rules, acceptance-criteria, test-scenarios, database-schema |
| Publishes | `claim.submitted`, `claim.status_changed` |
| Consumes | `fraud.assessed`, `fraud.review_completed`, `document.validated`, `policy.cancelled` (idempotent) |
| Calls | policy-service `GET /internal/policies/{id}` (SYSTEM token, 3 s timeout, 1 retry, fail closed → 503) and `POST /internal/policy-wordings/search` (coverage check, 2 s, no retry, fail open) |
| AI | Claim Classification Agent + Coverage Check Agent (RAG over policy wordings) (`AI_BACKEND=rules|claude|off`) — advisory only |

## Coverage check (RAG, FR-CLM-07)
On submission the claim description, policy type and AI category go to policy-service's clause search (BM25 over
that policy type's wording, top 6). The Coverage Check Agent turns the retrieved clauses into `LIKELY_COVERED`,
`LIKELY_NOT_COVERED` or `NEEDS_REVIEW` and must cite retrieved clause ids only (anything else is stripped and the
verdict downgraded). The result is stored in `coverage_assessments` and is **staff-only**:
`GET /api/v1/claims/{id}/coverage`, re-run with `POST` (e.g. if policy-service was down at submission).
It never changes status or approval guards (BR-13).

## Customer Support Agent (`POST /api/v1/support/chat`, CLM-BR-42…45)

The application service loads the caller's claim (AR-13) and passes only its facts to the `SupportResponder` port.
The adapter (`infrastructure/support/graph.py`) is a LangGraph workflow:

```
classify_intent ─┬─▶ rules_answer ───────────────▶ END   (rules backend)
                 └─▶ llm_answer ─┬─▶ guard ─┬─────▶ END   (grounded LLM answer)
                                 │          └─▶ rules_answer (status_mismatch / unsupported_number / decision_promise)
                                 └─▶ rules_answer          (LLM failure → ai_backend = rules-fallback)
```

The LLM path uses the AI-PROV-01 provider through AI-GUARD-01 and is audited as `ai_input` (CLM-BR-40). The prompt
is `infrastructure/support/prompt.md`.

## Lifecycle and guards

```
SUBMITTED ──▶ IN_REVIEW ──▶ APPROVED ──▶ CLOSED (settlement_reference required)
                   └──────▶ REJECTED ──▶ CLOSED        (reason required)
```

| Rule | Where enforced |
|---|---|
| BR-01 claim needs an ACTIVE, owned policy | submission, via live lookup in policy-service |
| BR-02 > ₹50,000 needs FIR number at submission **and** a valid FIR document before approval | submission + approval guard |
| BR-04 fraud review above configurable threshold (amount, or fraud agent says so) must be CLEARED | approval guard |
| Every claim must have a fraud assessment before approval | approval guard |
| BR-13 AI is advisory | classifier failure → claim still accepted; AI never changes status or the FIR rule |
| Fraud score / flags / AI rationale are staff-only | `staff_view` is null for customers |

## Run locally

```bash
pip install -r requirements-dev.txt && pip install -e shared
export JWT_SECRET=<same as customer- and policy-service>
PYTHONPATH=services/claim-service POLICY_SERVICE_URL=http://localhost:8002 \
  uvicorn claim_service.main:create_app --factory --port 8003
```

## Configuration

| Env var | Default | Rule |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/claim.db` | |
| `POLICY_SERVICE_URL` / `POLICY_SERVICE_TIMEOUT_SECONDS` | `http://localhost:8002` / 3 | CLM-BR-01/02 |
| `CUSTOMER_SERVICE_URL` | `http://localhost:8001` | KYC check at submission, fail closed (CLM-BR-37); customer status for the decision (CLM-BR-31) |
| `FRAUD_REVIEW_AMOUNT_THRESHOLD` | 100000.00 | BR-04 |
| `AI_BACKEND` | `rules` | `claude` needs `ANTHROPIC_API_KEY`; `off` disables triage and the coverage check |
| `SUPPORT_AI_BACKEND` | unset (→ `AI_BACKEND`) | Customer Support Agent: `rules`, `llm` (alias `claude`) or `off` (→ 503) (CLM-BR-43) |
| `COVERAGE_CHECK_ENABLED` / `COVERAGE_TOP_K` / `COVERAGE_TIMEOUT_SECONDS` | `true` / 6 / 2 | CLM-BR-21, 24 |
| `COVERAGE_AI_BACKEND` | unset (→ `AI_BACKEND`) | `llm` (alias `claude`) = LLM generation for the coverage check only (CLM-BR-26) |
| `COVERAGE_AI_MODEL` / `COVERAGE_AI_EFFORT` / `COVERAGE_LLM_TIMEOUT_SECONDS` | `AI_MODEL` or `claude-opus-5-5` / `medium` / 15 | CLM-BR-26; on Foundry the model is the **deployment name** |
| `COVERAGE_AI_PROVIDER` | `anthropic` | `foundry` = Claude in Microsoft Foundry (CLM-BR-27); `azure_openai` = Azure OpenAI deployment, e.g. GPT-4o (CLM-BR-28) |
| `AZURE_OPENAI_ENDPOINT` / `AZURE_OPENAI_API_KEY` / `OPENAI_API_VERSION` | unset / unset (→ Entra ID) / `2024-10-21` | CLM-BR-28 |
| `ANTHROPIC_FOUNDRY_RESOURCE` or `ANTHROPIC_FOUNDRY_BASE_URL` | unset | Foundry endpoint `https://<resource>.services.ai.azure.com/anthropic/` |
| `ANTHROPIC_FOUNDRY_API_KEY` | unset | unset → Microsoft Entra ID (`DefaultAzureCredential`, scope `https://ai.azure.com/.default`) |
| `COVERAGE_AI_FALLBACK_MODEL` | unset | Foundry only: second deployment used if the first declines (client-side refusal fallback) |

### Coverage check on Claude in Microsoft Foundry
```bash
pip install anthropic azure-identity
export COVERAGE_AI_BACKEND=claude COVERAGE_AI_PROVIDER=foundry
export ANTHROPIC_FOUNDRY_RESOURCE=<your-foundry-resource> COVERAGE_AI_MODEL=<deployment-name>
# auth: ANTHROPIC_FOUNDRY_API_KEY, or nothing + `az login` / managed identity (Entra ID)
```
| `MESSAGING_BACKEND` / `RABBITMQ_URL` | `memory` | `rabbitmq` starts consumer + outbox relay |
| `CONSUMER_QUEUE` / `CONSUMER_MAX_ATTEMPTS` | `claim-service.events` / 3 | DLQ afterwards |
| `RATE_LIMIT_PER_MINUTE` / `AUTH_RATE_LIMIT_PER_MINUTE` / `AI_RATE_LIMIT_PER_MINUTE` / `MAX_REQUEST_BYTES` / `RATE_LIMIT_ENABLED` | 300 / 20 / 20 / 1 MiB / true | HTTP security guardrails (SEC-15) |

## Tests

```bash
pytest services/claim-service                                  # 56 unit + integration
pytest tests/integration/test_claim_end_to_end.py              # 3 services + fraud & document agents
pytest tests/api-contract/test_claim_contract.py
```

## Security notes

| Threat | Mitigation |
|---|---|
| IDOR on claims | Ownership checked in the application layer → 404 |
| Fraudsters learning the model | Fraud score, flags, review outcome, AI rationale only in `staff_view` |
| Path injection into policy-service internal API | `policy_id` pattern-validated **and** fully URL-encoded (`/` → `%2F`) |
| Prompt injection in the description | Claim text delimited as untrusted; business rules computed in code (tested) |
| Downstream outage → wrong decision | Fail closed: `503 policy_service_unavailable`, no claim created |
| Lost updates during adjudication | DB-enforced optimistic locking → `409 concurrent_modification` |
| Premature payout | Approval blocked without FIR document, fraud assessment, and (when required) CLEARED review |

Accepted risk: claim-service mints its own SYSTEM token from the shared HS256 secret (local/dev model);
roadmap is RS256 with tokens from the identity provider.
