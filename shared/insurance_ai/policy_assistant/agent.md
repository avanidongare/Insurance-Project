# Policy Assistant Agent (RAG chatbot)

| | |
|---|---|
| Owner | fraud-ai-engineer |
| Consumer | policy-service `POST /api/v1/assistant/chat` (web UI: *Policy assistant*, *Ask about this policy*) |
| Requirement | FR-POL-07, POL-BR-30…35, skill.md §12 |
| Retrieval | policy-service BM25 clause index (`Bm25WordingIndex`, POL-BR-22) over the wording of one policy type; query = question + previous user turn (POL-BR-31) |
| Backends | `rules` (default, deterministic, extractive) · `llm` (AI-PROV-01 provider, opt-in via `ASSISTANT_AI_BACKEND`) |
| Prompt | [`prompt.md`](prompt.md) (`prompt_version` tracked in every response) |
| Dataset | [`evaluation-dataset.json`](evaluation-dataset.json) |
| Harness | `tests/ai-evals/test_ai_eval_gates.py` (policy_assistant runner) |

## Purpose
Let customers and staff ask plain-language questions about a motor policy ("Is flood damage covered?", "What
is the deductible?") and get an answer **grounded in, and citing, the policy wording**:

```
question (+ previous user turn) ──▶ policy-service BM25 search (policy type only, k = 4) ──▶ ranked clauses
                                                                                              │
             AssistantAnswer (answer + cited clause ids) ◀── Policy Assistant Agent ◀────────┘
```

It is advisory only (BR-13): it explains the wording and never says whether a claim will be paid.

## Input — `PolicyAssistantInput`
| Field | Type | Notes |
|---|---|---|
| `question` | str (1–500) | **untrusted** |
| `policy_type` | `COMPREHENSIVE` \| `THIRD_PARTY` | |
| `clauses` | RetrievedClause[] (≤ 8) | PolicyClause + `score`, highest first |
| `history` | ChatTurn[] (≤ 6) | `{role: user\|assistant, content ≤ 1000}` — **untrusted**, client-supplied |

## Output — `AssistantAnswer`
| Field | Rule |
|---|---|
| `answer` | ≤ 1200 chars, plain text |
| `answered` | false when the wording does not address the question |
| `cited_clauses` | ≤ 6 clause ids — **must be retrieved ids**; empty when `answered` is false |

## Backends
**rules** — extractive and deterministic. Takes the retrieved clauses scoring ≥ 50 % of the best score (at most 3)
and writes one line per clause: *Covered* / *Not covered* / *Condition* / *Deductible*, title, id and the clause's
opening sentence. No clause → a fixed "not in the wording" answer with `answered = false`.

**llm** — the prompt gives the model the clauses, the history and the question as tagged untrusted blocks; the
response is schema-constrained (AI-PROV-01) and passes AI-GUARD-01 (injection block, PII redaction, URL / markup /
prompt-leak rejection).

## Guards (POL-BR-33)
| Check | Effect |
|---|---|
| Cited id not among retrieved clauses | dropped, `uncited_clause:<n>` |
| `answered = true` with no valid citation | `answer_without_citation` → rules answer |
| Promises a claim outcome ("claim will be approved", "guaranteed", "you will be paid") | `decision_promise` → rules answer |
| LLM error, timeout, refusal, AI-GUARD-01 rejection | rules answer (fallback in policy-service) |

When the rules answer replaces the model's, `metadata.backend` is `rules`, so the API's `ai_backend` always names
the backend whose text the user sees.

## Evaluation
Rules backend, CI (`tests/ai-evals`): accuracy (answered flag correct **and** required clauses cited) ≥ 0.85,
citation precision ≥ 0.80, retrieval recall@4 ≥ 0.90, hallucination rate 0, p95 < 50 ms, cost $0.

## Known limits
- Lexical retrieval: paraphrases with no shared words miss (same limit as the coverage check; embeddings are M7).
- The assistant knows the wording, not the customer's own policy figures (sum insured, dates) — by design in v1.
