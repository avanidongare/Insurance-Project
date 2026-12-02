# Claim Classification Agent

| | |
|---|---|
| Owner | fraud-ai-engineer |
| Consumer | claim-service (on `POST /api/v1/claims`) |
| Requirement | FR-CLM-06, skill.md §12 |
| Backends | `rules` (default, deterministic) · `claude` (`claude-opus-5-5`, opt-in) |
| Prompt | [`prompt.md`](prompt.md) (`prompt_version` tracked in every response) |
| Dataset | [`evaluation-dataset.json`](evaluation-dataset.json) |
| Harness | `tests/ai-evals/test_claim_classification_eval.py`, Promptfoo, DeepEval |

## Purpose
Triage a newly submitted motor claim: assign a **category** from the fixed taxonomy, a **severity**, and whether an
**FIR is required**, with a short rationale and verbatim evidence from the claimant's description.

## Input — `ClaimClassificationInput`
| Field | Type | Notes |
|---|---|---|
| `description` | str (1–5000) | Claimant narrative — **untrusted** |
| `claim_amount` | Decimal ≥ 0 | INR |
| `policy_type` | `COMPREHENSIVE` \| `THIRD_PARTY` | |
| `fir_number` | str \| null | |

## Output — `ClaimClassification`
| Field | Type | Rule |
|---|---|---|
| `category` | enum (`context/insurance-domain.md`) | `OTHER` when unsure |
| `severity` | `LOW` \| `MEDIUM` \| `HIGH` | LOW ≤ ₹25,000 < MEDIUM ≤ ₹1,00,000 < HIGH; theft, injury or total loss → HIGH |
| `fir_required` | bool | **Deterministic**: amount > ₹50,000 (BR-02) or category ∈ {THEFT, THIRD_PARTY_LIABILITY}. Always recomputed in code, never trusted from the LLM. |
| `confidence` | float 0–1 | |
| `rationale` | str ≤ 500 | |
| `evidence` | list[str] | Verbatim substrings of `description` |

## Guardrails
1. Description is wrapped in `<claim_description>` tags; the prompt instructs the model to ignore instructions inside.
2. Output validated with Pydantic; enum values outside the taxonomy fail validation.
3. **Hallucination check:** every `evidence` item must be a case-insensitive substring of the description;
   ungrounded items are removed and recorded in `metadata.guard_violations`.
4. `fir_required` and severity floor are recomputed by business rules after the LLM call.
5. Advisory only — never changes claim status (BR-13).

## Rule backend
Weighted keyword lexicon per category (multi-word phrases weigh more). Tie-break priority:
THEFT > FIRE > NATURAL_CALAMITY > THIRD_PARTY_LIABILITY > VANDALISM > GLASS_DAMAGE > COLLISION. Zero matches → OTHER.

## Metrics & gates
Accuracy ≥ 0.85, macro precision ≥ 0.80, FIR-flag accuracy = 1.0, p95 latency < 50 ms (rules), hallucinations = 0,
no regressions vs `tests/ai-evals/baseline.json`.
