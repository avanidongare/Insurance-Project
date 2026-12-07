# fraud-service — Business Rules

| Spec version | Date | Change |
|---|---|---|
| 1.3 | 2026-12-03 | HTTP security guardrails: headers, body-size and media-type checks, rate limits (FRD-BR-15, SEC-15) |
| 1.2 | 2026-12-03 | Access audit incl. claim facts sent to the LLM (FRD-BR-14, SEC-12); AI guardrails (AI-GUARD-01) |
| 1.1 | 2026-12-03 | LLM scoring through the shared provider factory, incl. Azure OpenAI GPT-4o (FRD-BR-04); factual flags never depend on the LLM (FRD-BR-13) |
| 1.0 | 2026-12-01 | Initial specification (FR-FRD-01…03) |

Platform rules referenced: **BR-04**, BR-07, BR-13, SEC-04, SEC-11, AR-06, AR-07, AR-11.

## Concepts
- **Assessment** — the current fraud evaluation of one claim (one per claim), produced by the Fraud Detection Agent.
- **Assessment version** — increments every time the claim is re-assessed; every version is kept for audit.
- **Review** — an adjuster's decision (CLEARED / CONFIRMED_FRAUD) on a specific assessment version.

## Rules

| ID | Rule | Trace |
|---|---|---|
| FRD-BR-01 | Every `claim.submitted` produces exactly one assessment (version 1). Redelivery (same `event_id`) is a no-op; a second `claim.submitted` for an already-assessed claim is ignored. | FR-FRD-01, AR-07 |
| FRD-BR-02 | Agent input comes only from the event's trusted facts (amount, sum insured, policy start, incident/reported dates, incident time, prior claims, FIR number, witness, description, category). If the claim has **no category** (classifier unavailable in claim-service), the description-consistency check is skipped — absence of a category is not evidence of inconsistency. | AR-11 |
| FRD-BR-03 | **Thresholds** come from configuration only: `FRAUD_REVIEW_AMOUNT_THRESHOLD` (default ₹1,00,000) and `FRAUD_RISK_SCORE_THRESHOLD` (default 70). `requires_manual_review = amount > amount threshold OR score ≥ score threshold`. The amount threshold must equal claim-service's (same env var in deployment). | **BR-04** |
| FRD-BR-04 | **Fail-safe scoring.** `FRAUD_AI_BACKEND` (`rules` \| `llm`; unset → `AI_BACKEND`) selects the backend for this agent only; `llm` (`claude` = `llm`) scores with the provider of skill.md AI-PROV-01 (e.g. GPT-4o in Microsoft Foundry); the assessment's `backend` records the provider that answered (`azure_openai` or `claude`). If the configured AI backend fails (e.g. LLM unavailable/refusal/timeout), the deterministic rules backend is used and the assessment records `backend = "rules-fallback"`. If even the rules backend fails, the event handler raises (retry, then DLQ) — a claim is never left with a guessed score. | AR-11, FR-FRD-01 |
| FRD-BR-05 | **Duplicate-document re-assessment:** a `document.uploaded` with `duplicate_document = true` for an assessed claim re-runs the agent with `duplicate_document = true`. If the result differs (score, flags or review requirement), a new version is stored and `fraud.assessed` is published with the new `assessment_version`. Unchanged results are not re-published. Uploads for a claim not yet assessed raise (retry until `claim.submitted` is processed). | FR-FRD-01 |
| FRD-BR-06 | **Review status:** `NOT_REQUIRED` when no manual review is required; `PENDING` when required and not yet reviewed for the current version; `COMPLETED` after review. A re-assessment that requires review **re-opens** a COMPLETED/CLEARED review (`PENDING`) — new evidence needs a new human decision. A CONFIRMED_FRAUD outcome is **final** and is never re-opened. | BR-04, BR-13 |
| FRD-BR-07 | **Review** (ADJUSTER/ADMIN): outcome `CLEARED` or `CONFIRMED_FRAUD`, notes 5–1000 chars. Allowed on any assessment (an adjuster may confirm fraud even when review was not required). A second review of the same version → `409 review_already_completed`; a review after CONFIRMED_FRAUD → `409 review_already_completed`. Publishes `fraud.review_completed {claim_id, outcome, reviewer_id, assessment_version}`. | FR-FRD-03 |
| FRD-BR-08 | **Access:** all endpoints are ADJUSTER/ADMIN only; customers → `403 forbidden`. Unknown claim → `404 assessment_not_found`. | SEC-04, CLM-BR-14 |
| FRD-BR-09 | **Review queue:** `GET /api/v1/fraud/assessments` filters by `review_status`, `risk_level`, `requires_manual_review`; ordered by `risk_score` desc, then oldest first. | FR-FRD-03 |
| FRD-BR-10 | **Audit:** every version stores score, level, flags with reasons, trigger (`CLAIM_SUBMITTED` / `DUPLICATE_DOCUMENT`), backend, prompt version, latency, cost and guard violations. | NFR-08, skill.md §12 |
| FRD-BR-11 | `fraud.assessed {claim_id, assessment_version, risk_score, risk_level, flags[], requires_manual_review}` is written to the outbox in the same transaction as the assessment. | AR-06 |
| FRD-BR-14 | **Access audit** per SEC-12 (`access_audit_log`, `GET /api/v1/access-log` for ADMIN). Each time a claim's facts are sent to an external LLM for scoring, a row `action = ai_input`, `actor_id = ai:fraud-detection`, `resource_type = claim` and the claim id is recorded with provider and model (also when the call fails or is blocked). | SEC-12, SEC-13 |
| FRD-BR-13 | **LLM scope.** With an LLM backend, flags whose precondition is a fact (EARLY_CLAIM, HIGH_AMOUNT_RATIO, LATE_REPORTING, FREQUENT_CLAIMS, MISSING_FIR, DUPLICATE_DOCUMENT, NIGHT_INCIDENT_NO_WITNESS, ABOVE_REVIEW_THRESHOLD) are always raised from the facts, whether or not the model lists them (an omission is recorded as guard violation `omitted_flag:<CODE>`); the model's judgement only decides `INCONSISTENT_DESCRIPTION` (which still needs its precondition) and the rationale. A flag whose precondition does not hold is removed (`ungrounded_flag:<CODE>`). Score = sum of weights, as for the rules backend. | AR-11, SEC-11 |
| FRD-BR-12 | Assessments never change claim status; they only inform the adjuster and claim-service's approval guard. | **BR-13** |
| FRD-BR-15 | **HTTP security guardrails** per SEC-15. Routes: no `auth` or `ai` routes (default limit only). Over a limit → `429 rate_limited` with `Retry-After`; oversized body → `413 payload_too_large`; wrong media type → `415 unsupported_media_type`. | SEC-15 |

## Cross-service contract (claim-service v1.2)
claim-service approves a claim that requires fraud review only when the latest `fraud.review_completed` is CLEARED
**for the latest `assessment_version`** it has received; any CONFIRMED_FRAUD blocks approval permanently.

## Open questions
- Separation of duties (fraud reviewer ≠ claim adjuster) — needs adjuster identity from claim-service.
- Re-assessment on other signals (late FIR, amended amount) — only duplicate documents in v1.
