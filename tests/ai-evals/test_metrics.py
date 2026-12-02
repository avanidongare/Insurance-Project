"""Unit tests for harness metric functions — the gates are only as good as the arithmetic."""

import pytest
from eval_harness import (
    CaseResult,
    EvalReport,
    accuracy,
    f1,
    find_regressions,
    macro_precision,
    percentile,
    precision,
    recall,
)


def test_accuracy_precision_recall() -> None:
    y_true = [True, True, False, False, True]
    y_pred = [True, False, False, True, True]
    assert accuracy(y_true, y_pred) == pytest.approx(0.6)
    assert precision(y_true, y_pred, True) == pytest.approx(2 / 3)
    assert recall(y_true, y_pred, True) == pytest.approx(2 / 3)
    assert f1(2 / 3, 2 / 3) == pytest.approx(2 / 3)


def test_precision_with_no_predictions_is_vacuously_one() -> None:
    assert precision([True], [False], True) == 1.0


def test_macro_precision() -> None:
    assert macro_precision(["A", "B", "B"], ["A", "A", "B"]) == pytest.approx((0.5 + 1.0) / 2)


def test_percentile_interpolates() -> None:
    assert percentile([1, 2, 3, 4, 5], 50) == 3
    assert percentile([1, 2, 3, 4], 95) == pytest.approx(3.85)
    assert percentile([], 95) == 0.0


def _report(passing: list[str], acc: float) -> EvalReport:
    cases = [CaseResult(i, True, i in passing, {}, {}, 0.0, 0.0, False) for i in ("a", "b", "c")]
    return EvalReport("comp", "rules", "v1", "1", "now", {"accuracy": acc, "precision": 1.0}, cases)


def test_regression_detection() -> None:
    baseline = {"comp": {"rules": {"strict_passing_cases": ["a", "b"], "metrics": {"accuracy": 0.9, "precision": 1.0}}}}
    assert find_regressions(_report(["a", "b", "c"], 0.95), baseline) == []
    regressions = find_regressions(_report(["a"], 0.8), baseline)
    assert "b" in regressions
    assert any(r.startswith("metric:accuracy") for r in regressions)
    assert find_regressions(_report([], 0.0), {}) == []
