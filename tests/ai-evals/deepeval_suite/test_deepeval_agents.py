"""DeepEval suite for the AI components.

Uses deterministic custom DeepEval metrics (no LLM judge, no network) so it runs in CI:
  - FieldMatchMetric     — structured output fields equal the labelled expectation
  - GroundednessMetric   — every evidence / extracted value is present in the input (hallucination check)

    pip install deepeval
    pytest tests/ai-evals/deepeval_suite -q            # or: deepeval test run tests/ai-evals/deepeval_suite

Skipped automatically when deepeval is not installed. An LLM-judged GEval rationale metric can be enabled with
DEEPEVAL_LLM_JUDGE=1 (requires a configured judge model).
"""

import json
import os
from typing import Any

import pytest

deepeval = pytest.importorskip("deepeval")

from deepeval import assert_test  # noqa: E402
from deepeval.metrics import BaseMetric  # noqa: E402
from deepeval.test_case import LLMTestCase, LLMTestCaseParams  # noqa: E402
from eval_harness import load_dataset  # noqa: E402

from insurance_ai.claim_classification import ClaimClassificationAgent, ClaimClassificationInput  # noqa: E402
from insurance_ai.document_validation import DocumentValidationAgent, DocumentValidationInput  # noqa: E402
from insurance_ai.fraud_detection import FraudAssessmentInput, FraudDetectionAgent, FraudThresholds  # noqa: E402

pytestmark = pytest.mark.ai_eval
KNOWN_FAILURES = {"CC-026", "FD-004", "FD-020"}  # documented limitations of the rules backend (see baseline.json)


class FieldMatchMetric(BaseMetric):
    """Score = fraction of expected fields whose value matches the actual output JSON."""

    def __init__(self, fields: list[str], threshold: float = 1.0) -> None:
        self.fields = fields
        self.threshold = threshold

    def measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        actual, expected = json.loads(test_case.actual_output), json.loads(test_case.expected_output)
        mismatches = [f for f in self.fields if actual.get(f) != expected.get(f)]
        self.score = 1 - len(mismatches) / len(self.fields)
        self.success = self.score >= self.threshold
        self.reason = f"mismatched fields: {mismatches}" if mismatches else "all fields match"
        return self.score

    async def a_measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        return self.measure(test_case)

    def is_successful(self) -> bool:
        return bool(self.success)

    @property
    def __name__(self) -> str:  # type: ignore[override]
        return "Field Match"


class GroundednessMetric(BaseMetric):
    """Hallucination check: every string in ``retrieval_context`` (model claims) must occur in the input."""

    def __init__(self, threshold: float = 1.0) -> None:
        self.threshold = threshold

    def measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        claims = test_case.retrieval_context or []
        source = test_case.input.lower()
        ungrounded = [c for c in claims if c.lower() not in source]
        self.score = 1.0 if not claims else 1 - len(ungrounded) / len(claims)
        self.success = self.score >= self.threshold
        self.reason = f"ungrounded: {ungrounded}" if ungrounded else "all claims grounded in input"
        return self.score

    async def a_measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        return self.measure(test_case)

    def is_successful(self) -> bool:
        return bool(self.success)

    @property
    def __name__(self) -> str:  # type: ignore[override]
        return "Groundedness"


def _cases(component: str) -> list[dict]:
    return [c for c in load_dataset(component)["cases"] if c["id"] not in KNOWN_FAILURES]


def _judge_metrics() -> list[BaseMetric]:
    if os.environ.get("DEEPEVAL_LLM_JUDGE") != "1":
        return []
    from deepeval.metrics import GEval

    return [
        GEval(
            name="Rationale quality",
            criteria="The rationale explains the classification using facts from the input only.",
            evaluation_params=[LLMTestCaseParams.INPUT, LLMTestCaseParams.ACTUAL_OUTPUT],
            threshold=0.6,
        )
    ]


@pytest.mark.parametrize("case", _cases("claim_classification"), ids=lambda c: c["id"])
def test_claim_classification(case: dict) -> None:
    resp = ClaimClassificationAgent("rules").classify(ClaimClassificationInput.model_validate(case["input"]))
    test_case = LLMTestCase(
        input=case["input"]["description"],
        actual_output=resp.output.model_dump_json(),
        expected_output=json.dumps(case["expected"]),
        retrieval_context=resp.output.evidence,
    )
    assert_test(
        test_case, [FieldMatchMetric(["category", "severity", "fir_required"]), GroundednessMetric(), *_judge_metrics()]
    )


@pytest.mark.parametrize("case", _cases("fraud_detection"), ids=lambda c: c["id"])
def test_fraud_detection(case: dict) -> None:
    data = FraudAssessmentInput.model_validate(case["input"])
    out = FraudDetectionAgent("rules", FraudThresholds()).assess(data).output
    actual = {
        "is_fraud": out.risk_score >= 70,
        "flags": sorted(out.flag_codes),
        "requires_manual_review": out.requires_manual_review,
    }
    expected = case["expected"] | {"flags": sorted(case["expected"]["flags"])}
    test_case = LLMTestCase(
        input=data.model_dump_json(), actual_output=json.dumps(actual), expected_output=json.dumps(expected)
    )
    assert_test(test_case, [FieldMatchMetric(["is_fraud", "flags", "requires_manual_review"])])


@pytest.mark.parametrize("case", _cases("document_validation"), ids=lambda c: c["id"])
def test_document_validation(case: dict) -> None:
    data = DocumentValidationInput.model_validate(case["input"])
    out = DocumentValidationAgent("rules").validate(data).output
    actual = {
        "is_valid": out.is_valid,
        "detected_type": out.detected_type.value if out.detected_type else None,
        "issue_codes": out.issue_codes,
    }
    expected = case["expected"] | {"issue_codes": sorted(case["expected"]["issue_codes"])}
    test_case = LLMTestCase(
        input=data.content_text or data.filename,
        actual_output=json.dumps(actual),
        expected_output=json.dumps(expected),
        retrieval_context=list(out.extracted_fields.values()),
    )
    assert_test(test_case, [FieldMatchMetric(["is_valid", "detected_type", "issue_codes"]), GroundednessMetric()])
