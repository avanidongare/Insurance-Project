# fraud-service

Fraud scoring of every claim, re-assessment on new evidence, and human review — the BR-04 control.

| | |
|---|---|
| Status | ✅ Complete (M5) |
| Port | 8005 |
| Specs | [`specs/`](specs/) — api-spec, business-rules, acceptance-criteria, test-scenarios, database-schema |
| Consumes | `claim.submitted` (score v1), `document.uploaded` (re-score on duplicate documents) |
| Publishes | `fraud.assessed` (with `assessment_version`), `fraud.review_completed` |
| Users | ADJUSTER / ADMIN only — customers can never see fraud data |
| AI | Fraud Detection Agent (`AI_BACKEND=rules|claude`); rules fallback if the configured backend fails |

## How the control works end to end

```
claim.submitted ──▶ assess v1 ──▶ fraud.assessed v1 ──▶ claim-service: approval needs an assessment
                                     │ requires review? (amount > threshold OR score ≥ threshold)
adjuster ──▶ POST …/review CLEARED ──▶ fraud.review_completed (v1) ──▶ approval allowed
document.uploaded (duplicate) ──▶ assess v2 ──▶ fraud.assessed v2 ──▶ review re-opened; v1 clearance no longer counts
adjuster ──▶ CONFIRMED_FRAUD ──▶ final: claim can never be approved
```

| Review status | Meaning |
|---|---|
| `NOT_REQUIRED` | Below both thresholds |
| `PENDING` | Needs a decision for the current version (also after new evidence) |
| `COMPLETED` | Decided for the current version (CONFIRMED_FRAUD is final) |

## Run locally

```bash
pip install -r requirements-dev.txt && pip install -e shared
PYTHONPATH=services/fraud-service uvicorn fraud_service.main:create_app --factory --port 8005
```

## Configuration

| Env var | Default | Rule |
|---|---|---|
| `FRAUD_REVIEW_AMOUNT_THRESHOLD` | 100000.00 | BR-04 — **must equal claim-service's value** |
| `FRAUD_RISK_SCORE_THRESHOLD` | 70 | BR-04 |
| `AI_BACKEND` | `rules` | `claude` needs `ANTHROPIC_API_KEY`; falls back to rules on failure |
| `MESSAGING_BACKEND` / `RABBITMQ_URL` | `memory` | `rabbitmq` starts consumer + outbox relay |
| `RATE_LIMIT_PER_MINUTE` / `AUTH_RATE_LIMIT_PER_MINUTE` / `AI_RATE_LIMIT_PER_MINUTE` / `MAX_REQUEST_BYTES` / `RATE_LIMIT_ENABLED` | 300 / 20 / 20 / 1 MiB / true | HTTP security guardrails (SEC-15) |

## Tests

```bash
pytest services/fraud-service                                  # unit + integration
pytest tests/integration/test_fraud_review_end_to_end.py       # review re-opened by a duplicate FIR (4 services)
```

## Security notes
- Staff-only API; customers get 403 on every endpoint (fraud signals must not coach fraudsters).
- Thresholds come from configuration, never from the model or prompt (BR-04).
- The claim description is untrusted; the agent wraps it and guards against invented flags (`insurance_ai`).
- Every assessment version is kept with backend, prompt version, latency, cost and guard violations (audit).
