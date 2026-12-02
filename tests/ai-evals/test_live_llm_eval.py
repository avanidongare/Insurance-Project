"""Live evaluation of the Claude backend. Costs money: runs only with AI_BACKEND=claude and an API key.

AI_BACKEND=claude ANTHROPIC_API_KEY=... pytest tests/ai-evals/test_live_llm_eval.py -m llm
"""

import os

import pytest
from eval_harness import GATES, RUNNERS, write_report

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(
        os.environ.get("AI_BACKEND") != "claude" or not os.environ.get("ANTHROPIC_API_KEY"),
        reason="live LLM eval disabled (set AI_BACKEND=claude and ANTHROPIC_API_KEY)",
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
