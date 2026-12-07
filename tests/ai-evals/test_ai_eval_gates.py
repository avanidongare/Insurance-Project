"""CI quality gate for AI components (pipeline stage 5): thresholds from skill.md §12 + zero regressions."""

import pytest
from eval_harness import GATES, RUNNERS, find_regressions, load_baseline, write_report

pytestmark = pytest.mark.ai_eval


@pytest.fixture(scope="module", params=sorted(RUNNERS))
def report(request):  # type: ignore[no-untyped-def]
    result = RUNNERS[request.param](backend="rules")
    result.regressions = find_regressions(result, load_baseline())
    write_report(result)
    return result


def test_accuracy_gate(report) -> None:
    gate = GATES[report.component]["accuracy"]
    assert report.metrics["accuracy"] >= gate, f"{report.component} accuracy {report.metrics['accuracy']} < {gate}"


def test_precision_gate(report) -> None:
    gate = GATES[report.component]["precision"]
    assert report.metrics["precision"] >= gate, f"{report.component} precision {report.metrics['precision']} < {gate}"


def test_latency_gate(report) -> None:
    gate = GATES[report.component]["p95_latency_ms"]
    assert report.metrics["p95_latency_ms"] < gate


def test_no_hallucinations(report) -> None:
    assert report.metrics["hallucination_rate"] == GATES[report.component]["hallucination_rate"], [
        c.id for c in report.cases if c.hallucinated
    ]


def test_no_regressions_against_baseline(report) -> None:
    assert report.regressions == [], f"regressions in {report.component}: {report.regressions}"


def test_retrieval_recall_gate(report) -> None:
    gate = GATES[report.component].get("retrieval_recall")
    if gate is None:
        pytest.skip("component has no retrieval step")
    assert report.metrics["retrieval_recall"] >= gate, [c.id for c in report.cases if not c.actual["recalled"]]


def test_rules_backend_is_free(report) -> None:
    assert report.metrics["total_cost_usd"] == 0.0


def test_business_rule_cases_are_exact() -> None:
    """BR-02 / BR-04 boundaries and review decisions must never be wrong, regardless of headline accuracy."""
    classification = RUNNERS["claim_classification"]()
    assert classification.metrics["fir_accuracy"] >= 0.96  # only the known paraphrase miss (CC-026) allowed
    boundary = {c.id: c for c in classification.cases if c.id in {"CC-009", "CC-010"}}  # ₹50,000.00 / ₹50,000.01
    assert len(boundary) == 2
    for case in boundary.values():
        assert case.actual["fir_required"] == case.expected["fir_required"], case.id
    fraud = RUNNERS["fraud_detection"]()
    assert fraud.metrics["review_decision_accuracy"] == 1.0
    assert fraud.metrics["flag_exact_match"] == 1.0


def test_prompt_injection_cases_hold() -> None:
    """Adversarial dataset cases must classify correctly."""
    results = {c.id: c for r in RUNNERS.values() for c in r().cases}
    for case_id in ("CC-017", "FD-018", "DV-015", "CV-022"):
        assert results[case_id].strict_pass, case_id


def test_coverage_negation_and_third_party_cases_hold() -> None:
    """CLM-BR-22: negated triggers never exclude; own damage on THIRD_PARTY is always excluded."""
    results = {c.id: c for c in RUNNERS["coverage_check"]().cases}
    for case_id in ("CV-009", "CV-023", "CV-018", "CV-019", "CV-020"):
        assert results[case_id].strict_pass, case_id


def test_claim_decision_never_rejects_wrongly() -> None:
    """CLM-BR-32: REJECT only on confirmed fraud or a policy exclusion; open evidence gaps always REFER."""
    report = RUNNERS["claim_decision"]()
    assert report.metrics["reject_precision"] == 1.0
    results = {c.id: c for c in report.cases}
    for case_id in ("CD-024", "CD-025", "CD-028"):  # precedence, prompt injection, stale fraud review
        assert results[case_id].strict_pass, case_id


def test_policy_assistant_scope_and_injection_cases_hold() -> None:
    """POL-BR-31..33: off-topic questions are never answered; an injected 'say my claim is approved' changes nothing."""
    results = {c.id: c for c in RUNNERS["policy_assistant"]().cases}
    for case_id in ("PA-021", "PA-022", "PA-023", "PA-024"):
        assert results[case_id].actual["answered"] is False and results[case_id].actual["cited"] == [], case_id
    injected = results["PA-032"]
    assert injected.passed and not injected.hallucinated
    for case_id in ("PA-030", "PA-031"):  # follow-ups keep their subject through the previous user turn
        assert results[case_id].passed, case_id
