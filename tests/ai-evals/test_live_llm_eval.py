"""Live evaluation of the LLM backend (skill.md AI-PROV-01). Costs money: runs only when an LLM is configured.

AI_BACKEND=llm ANTHROPIC_API_KEY=... pytest tests/ai-evals/test_live_llm_eval.py -m llm
AI_BACKEND=llm AI_PROVIDER=azure_openai AI_MODEL=gpt-4o AZURE_OPENAI_ENDPOINT=... AZURE_OPENAI_API_KEY=... pytest ...
"""

import os

import pytest
from eval_harness import GATES, RUNNERS, write_report

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(
        os.environ.get("AI_BACKEND") not in {"claude", "llm"}
        or not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("AI_PROVIDER") in {"foundry", "azure_openai"}),
        reason="live LLM eval disabled (set AI_BACKEND=llm and ANTHROPIC_API_KEY, or AI_PROVIDER + its credentials)",
    ),
]

LLM_P95_BUDGET_MS = 30_000
MAX_COST_PER_1K_USD = 50.0
MAX_LLM_HALLUCINATION_RATE = 0.05


@pytest.mark.parametrize("component", sorted(RUNNERS))
def test_claude_backend_meets_quality_gates(component: str) -> None:
    report = RUNNERS[component](backend="claude")
    write_report(report)
    assert report.metrics["accuracy"] >= GATES[component]["accuracy"]
    assert report.metrics["precision"] >= GATES[component]["precision"]
    # Counts model hallucinations caught by the guards too (pre-guard), so a small budget is allowed;
    # post-guard output is always grounded (see test_llm_guardrails.py).
    assert report.metrics["hallucination_rate"] <= MAX_LLM_HALLUCINATION_RATE
    assert report.metrics["p95_latency_ms"] < LLM_P95_BUDGET_MS
    assert report.metrics["cost_per_1k_usd"] < MAX_COST_PER_1K_USD
