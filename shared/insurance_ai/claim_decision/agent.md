# Claim Decision Agent

| | |
|---|---|
| Owner | fraud-ai-engineer |
| Consumer | claim-service — `POST /api/v1/claims/{id}/decision-recommendation` (ADJUSTER, ADMIN) |
| Requirement | FR-CLM-08, CLM-BR-29…35, DOC-BR-16/17, CUS-BR-20, **BR-13** |
| Backends | `rules` (default, deterministic) · `claude` (`claude-opus-5-5`, opt-in via `DECISION_AI_BACKEND`) |
| Prompt | [`prompt.md`](prompt.md) (`prompt_version` tracked in every response) |
| Dataset | [`evaluation-dataset.json`](evaluation-dataset.json) |
| Harness | `tests/ai-evals/test_ai_eval_gates.py` (claim_decision runner), `tests/ai-evals/test_llm_guardrails.py` |

## Purpose
Recommend **ACCEPT / REJECT / REFER** for a claim in review, with the reasons and what is still missing. It is a
recommendation: the claim only changes when an adjuster transitions it, every approval guard (CLM-BR-10) still
applies, and claim-service records whether the adjuster agreed (CLM-BR-34).

```
customer status ─┐   (customer-service /internal)
policy snapshot ─┤
medical docs ────┤   (document.validated → claim_documents)
claim history ───┼──▶ ClaimDecisionInput ──▶ Claim Decision Agent ──▶ ACCEPT | REJECT | REFER + reasons
accident report ─┤                                                      │
fraud, FIR, coverage                                                    ▼
                                                    adjuster confirms / overrides (transition)
```

## Input — `ClaimDecisionInput` (no personal identifiers)
| Field | Source | Notes |
|---|---|---|
| `customer` | customer-service | `{status, customer_since}` or **null** when unavailable. No name, contact, address, DOB/age. |
| `policy` | claim snapshot | `{policy_type, start_date, end_date, sum_insured, policy_cancelled}` |
| `documents[]` | `claim_documents` | `{doc_type, is_valid, issues[]}` — medical documents and accident reports among them; never document text |
| `history` | claim-service | other claims of the customer: `{total, last_12_months, rejected, confirmed_fraud}` |
| `fraud` | `fraud.assessed` / `fraud.review_completed` | score, level, flags, review required, outcome, `cleared_for_latest`; null if not assessed |
| `coverage` | coverage check | verdict + triggered exclusions; null if not assessed |
| `claim_amount`, dates, `category`, `severity`, `injury_involved`, `fir_required`, `fir_document_received`, `late_reported` | claim | |
| `description` | claim | **untrusted** claimant text |

## Output — `ClaimDecision`
`recommendation` · `confidence` 0–1 · `reasons[] {code, detail}` (closed set) · `missing_information[]` · `rationale` ≤ 500.

## Rules backend (CLM-BR-32)
`conditions()` lists every condition that holds; precedence **REJECT > REFER > ACCEPT**.

| Grade | Codes |
|---|---|
| REJECT | `FRAUD_CONFIRMED`, `COVERAGE_EXCLUSION` |
| REFER | `FRAUD_ASSESSMENT_PENDING`, `FRAUD_REVIEW_PENDING`, `FIR_DOCUMENT_MISSING`, `FIR_DOCUMENT_INVALID`, `MEDICAL_EVIDENCE_MISSING`, `MEDICAL_EVIDENCE_INVALID`, `ACCIDENT_REPORT_MISSING`, `ACCIDENT_REPORT_INVALID`, `OTHER_DOCUMENT_INVALID`, `CUSTOMER_DEACTIVATED`, `CUSTOMER_PROFILE_UNAVAILABLE`, `COVERAGE_UNCLEAR`, `PRIOR_CONFIRMED_FRAUD`, `FREQUENT_PRIOR_CLAIMS` |
| Informational | `FIR_DOCUMENT_VALID`, `MEDICAL_EVIDENCE_VALID`, `ACCIDENT_REPORT_VALID`, `LOW_FRAUD_RISK`, `HIGH_FRAUD_RISK`, `FRAUD_REVIEW_CLEARED`, `COVERAGE_CONFIRMED`, `CLEAN_CLAIM_HISTORY`, `LATE_REPORTING`, `HIGH_AMOUNT_RATIO`, `POLICY_CANCELLED_AFTER_INCIDENT` |

Documents are judged per group (FIR; medical = MEDICAL_REPORT / HOSPITAL_BILL / DISCHARGE_SUMMARY; ACCIDENT_REPORT;
each other type): a group is *valid* if any of its documents is valid, *invalid* if all recorded ones are invalid, so a
corrected re-upload clears an earlier failure. Medical evidence is checked only when `injury_involved`. An accident
report is expected when `injury_involved`, or for COLLISION / THIRD_PARTY_LIABILITY above ₹50,000.

## Guardrails (LLM backend, CLM-BR-33)
1. Facts are sent as JSON and the description as untrusted text (`<claim_facts>`, `<claim_description>`).
2. Output validated with Pydantic (closed enums for recommendation, reason codes, missing information).
3. `apply_decision_guard`: reasons whose fact does not hold are removed (`unsupported_reason:n`); every deciding
   condition is added back so the adjuster always sees it; ACCEPT with an open condition → REFER
   (`accept_with_open_condition`); REJECT without `FRAUD_CONFIRMED` / `COVERAGE_EXCLUSION` → REFER
   (`reject_without_grounds`); a REFER that rested only on reasons which do not hold → the rules ACCEPT
   (`refer_without_grounds`; a REFER citing no deciding reason is a judgement and is kept). Corrected results have
   confidence ≤ 0.5.
6. **LLM provider** (skill.md AI-PROV-01): Claude or Azure OpenAI GPT-4o. Live GPT-4o run (2026-12-03): accuracy
   1.0 after the guard, but 38% of answers cited a reason that does not hold (e.g. a valid FIR read as missing),
   all removed by the guard. An LLM failure falls back to rules (CLM-BR-36).
4. **Fairness:** personal characteristics are not in the input, and the only REJECT grounds are confirmed fraud and a
   policy exclusion, so neither backend can reject on who the customer is.
5. Advisory only (BR-13).

## Evaluation
Labels follow CLM-BR-32 as an experienced adjuster would apply it; the rules backend implements that table, so its
score mainly guards against regressions, and the dataset is the yardstick for an LLM backend.
| Metric | Gate |
|---|---|
| Recommendation accuracy | ≥ 0.90 |
| Macro precision over recommendations | ≥ 0.90 |
| REJECT precision (never reject wrongly) | 1.0 |
| Unsupported reasons (hallucination) | 0 |
| p95 latency (rules) | < 50 ms |
