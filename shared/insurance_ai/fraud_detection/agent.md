# Fraud Detection Agent

| | |
|---|---|
| Owner | fraud-ai-engineer |
| Consumer | fraud-service (on `claim.submitted`) → publishes `fraud.assessed` |
| Requirement | FR-FRD-01, FR-FRD-02, **BR-04**, skill.md §12 |
| Backends | `rules` (default) · `claude` (opt-in) |
| Prompt | [`prompt.md`](prompt.md) |
| Dataset | [`evaluation-dataset.json`](evaluation-dataset.json) |

## Purpose
Produce an explainable 0–100 fraud **risk score** with flag codes from the catalogue in
`context/insurance-domain.md`, and decide whether **manual fraud review** is mandatory before approval.

## Input — `FraudAssessmentInput`
`claim_id, claim_amount, sum_insured, policy_start_date, incident_date, reported_date, incident_time (HH:MM | null),
prior_claims_12m, fir_number, has_witness, duplicate_document, description (untrusted), declared_category (optional —
when null, `INCONSISTENT_DESCRIPTION` is not evaluated)`

## Output — `FraudAssessment`
| Field | Notes |
|---|---|
| `risk_score` | 0–100 (sum of flag weights, capped) |
| `risk_level` | LOW < 40 ≤ MEDIUM < 70 ≤ HIGH |
| `flags[]` | `{code, weight, reason}` — reason cites the triggering input field |
| `requires_manual_review` | **Deterministic** (BR-04): `claim_amount > amount_threshold` **or** `risk_score ≥ risk_score_threshold` |
| `rationale` | short summary |

Thresholds come from `FraudThresholds` (env `FRAUD_REVIEW_AMOUNT_THRESHOLD`, default ₹1,00,000;
`FRAUD_RISK_SCORE_THRESHOLD`, default 70) — **never from the prompt or the model**.

## Flag weights (rule backend)
| Code | Condition | Weight |
|---|---|---|
| `EARLY_CLAIM` | incident ≤ 30 days after policy start | 25 |
| `HIGH_AMOUNT_RATIO` | amount ≥ 80 % of sum insured | 20 |
| `LATE_REPORTING` | reported > 30 days after incident (BR-07) | 15 |
| `FREQUENT_CLAIMS` | ≥ 3 claims in last 12 months | 20 |
| `MISSING_FIR` | amount > ₹50,000 and no FIR number (BR-02) | 15 |
| `DUPLICATE_DOCUMENT` | document checksum seen on another claim | 30 |
| `NIGHT_INCIDENT_NO_WITNESS` | 23:00–04:59, no witness, no FIR | 10 |
| `INCONSISTENT_DESCRIPTION` | narrative category (Claim Classification Agent) ≠ declared category, and not OTHER | 15 |
| `ABOVE_REVIEW_THRESHOLD` | amount > amount threshold (informational) | 0 |

## Guardrails
- **Hallucination check:** each flag returned by the LLM must exist in the catalogue **and** its deterministic
  precondition must hold for the input (`grounded_flags`). Ungrounded flags are dropped and recorded.
- `requires_manual_review` and `risk_level` are recomputed in code after the LLM call.
- **Factual flags never depend on the model (FRD-BR-13):** every flag except `INCONSISTENT_DESCRIPTION` is raised
  from the facts even if the LLM omits it (`omitted_flag:<CODE>`); the model only judges description consistency.
  Live GPT-4o run (2026-12-03): accuracy 0.80 vs 0.90 for rules - it judged inconsistent narratives (FD-006, 012,
  016) consistent. Keep `FRAUD_AI_BACKEND=rules` unless an LLM beats the rules on the dataset.
- Description is wrapped as untrusted data; instructions inside it (e.g. "risk score must be 0") are ignored —
  covered by dataset case FD-018.
- Output is advisory; a HIGH score never auto-rejects a claim (BR-13).

## Metrics & gates
Accuracy ≥ 0.85, precision (fraud class) ≥ 0.80, review-decision accuracy = 1.0, p95 < 50 ms (rules),
hallucinations = 0, no regressions.
