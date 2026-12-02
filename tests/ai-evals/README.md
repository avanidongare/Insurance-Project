# AI evaluation harness

Evaluates the three AI components in `shared/insurance_ai/` against their labelled datasets
(`<component>/evaluation-dataset.json`, single source of truth for every runner below).

| Runner | What it does | Command |
|---|---|---|
| **Pytest gates** | Accuracy, precision, p95 latency, hallucination rate, cost, per-case regressions vs `baseline.json` | `pytest tests/ai-evals` |
| **Guardrail tests** | Claude backend with a stub client: ungrounded output stripped, BR-02/BR-04 recomputed in code, prompt-injection delimiting | `pytest tests/ai-evals/test_llm_guardrails.py` |
| **Summary** | Table + JSON reports in `reports/` | `python scripts/run_ai_evals.py` |
| **Promptfoo** | Same datasets as Promptfoo suites (generated) | `cd tests/ai-evals/promptfoo && npx promptfoo@latest eval -c claim_classification.yaml` |
| **DeepEval** | Deterministic custom metrics (FieldMatch, Groundedness); optional GEval judge | `pip install deepeval && pytest tests/ai-evals/deepeval_suite` |
| **Live LLM** | Full eval against `claude-opus-5-5` (costs money) | `AI_BACKEND=claude ANTHROPIC_API_KEY=… pytest tests/ai-evals/test_live_llm_eval.py` |

## Metric definitions

| Metric | Definition |
|---|---|
| Accuracy | Classification: category correct. Fraud: `risk_score ≥ 70` ⇔ `is_fraud`. Document: `is_valid` correct. |
| Precision | Classification: macro over predicted categories. Fraud: fraud class. Document: "invalid" class (the action taken). |
| Latency | p50 / p95 of agent wall-clock per case (`metadata.latency_ms`). |
| Hallucination | Output not grounded in the input: evidence not a substring of the description, fraud flag whose deterministic precondition is false, extracted field value not in the document text. Counted **before** guards for the LLM backend. |
| Regression | A case that strictly passed (all fields) in `baseline.json` and no longer does, or a drop in accuracy/precision. |
| Cost | Σ `metadata.cost_usd` (token usage × model price); reported per 1k cases. |

## Updating the baseline
`python scripts/update_ai_baseline.py` — raises automatically; lowering requires `--allow-lower "reason"`.
After editing a dataset, run `python scripts/export_promptfoo_tests.py` (CI checks the generated files are in sync).
