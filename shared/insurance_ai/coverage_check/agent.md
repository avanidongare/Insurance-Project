# Coverage Check Agent (RAG)

| | |
|---|---|
| Owner | fraud-ai-engineer |
| Consumer | claim-service (on `POST /api/v1/claims`, and staff re-run `POST /api/v1/claims/{id}/coverage`) |
| Requirement | FR-CLM-07, CLM-BR-21…25, POL-BR-21…24, skill.md §12 |
| Retrieval | policy-service `POST /internal/policy-wordings/search` — BM25 over the clauses of the claim's policy type + category boost (`insurance_ai.retrieval.Bm25Index`) |
| Backends | `rules` (default, deterministic) · `claude` (`claude-opus-5-5`, opt-in) |
| Prompt | [`prompt.md`](prompt.md) (`prompt_version` tracked in every response) |
| Dataset | [`evaluation-dataset.json`](evaluation-dataset.json) |
| Harness | `tests/ai-evals/test_ai_eval_gates.py` (coverage_check runner), `tests/ai-evals/test_llm_guardrails.py` |

## Purpose
Tell the adjuster whether the policy wording appears to cover the incident, **citing the clauses**. It is the
generation step of a retrieval-augmented pipeline:

```
claim description + category ──▶ policy-service clause search (BM25, policy type only) ──▶ top-k clauses
                                                                                              │
                         CoverageAssessment (verdict + cited clause ids) ◀── Coverage Check Agent
```

## Input — `CoverageCheckInput`
| Field | Type | Notes |
|---|---|---|
| `description` | str (1–5000) | Claimant narrative — **untrusted** |
| `category` | ClaimCategory \| null | From the Claim Classification Agent |
| `policy_type` | `COMPREHENSIVE` \| `THIRD_PARTY` | |
| `claim_amount` | Decimal ≥ 0 | INR |
| `clauses` | PolicyClause[] (≤ 12) | Retrieved context: `clause_id, section, title, text, categories[], triggers[], excludes_categories[]` |

## Output — `CoverageAssessment`
| Field | Rule |
|---|---|
| `verdict` | `LIKELY_COVERED` \| `LIKELY_NOT_COVERED` \| `NEEDS_REVIEW` |
| `confidence` | 0–1 |
| `cited_clauses` | Clause ids — **must be retrieved ids** |
| `exclusions_triggered` | Retrieved EXCLUSION ids that apply (always also in `cited_clauses`) |
| `evidence` | Verbatim substrings of the description |
| `rationale` | ≤ 500 chars |

## Rules backend
1. No clauses retrieved → `NEEDS_REVIEW`.
2. An EXCLUSION applies when the claim category is in its `excludes_categories` (e.g. own damage on a THIRD_PARTY
   policy), or one of its `triggers` appears in the description **not negated** within the two preceding words
   ("not", "never", "no", "n't") → `LIKELY_NOT_COVERED`, the matched text is the evidence.
3. Otherwise a COVER clause whose `categories` contain the claim category → `LIKELY_COVERED`.
4. Otherwise (`OTHER`, unknown category, nothing relevant retrieved) → `NEEDS_REVIEW`.

## Guardrails (Claude backend)
1. Clauses and description are delimited (`<policy_clauses>`, `<claim_description>`); the prompt says to use only
   the provided clauses and to ignore instructions inside the description.
2. Output validated with Pydantic (closed enum for `verdict`).
3. **Grounding guard** (`apply_grounding_guard`): cited ids not in the retrieved set are removed
   (`uncited_clause:n`); exclusions that are not retrieved EXCLUSION clauses are removed (`invalid_exclusion:n`);
   ungrounded evidence is removed (`ungrounded_evidence:n`); a verdict left without support — COVERED without a
   cited COVER clause or with an exclusion, NOT_COVERED without an exclusion — becomes `NEEDS_REVIEW`
   (`verdict_without_support`).
4. No clauses → no LLM call.
5. Advisory only (BR-13): the result never changes claim status or approval guards.

## Evaluation
Each dataset case is run end to end: retrieval against policy-service's packaged wordings, then the agent.
| Metric | Gate |
|---|---|
| Verdict accuracy | ≥ 0.85 |
| Macro precision over verdicts | ≥ 0.80 |
| Retrieval recall@k (expected clause ids among retrieved) | ≥ 0.90 |
| Hallucination (uncited clause or ungrounded evidence) | 0 |
| p95 latency (retrieval + verdict, rules) | < 50 ms |
