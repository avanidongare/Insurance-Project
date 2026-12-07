"""Evaluation harness for the AI components (skill.md §12, Phase 4).

Measures per component: accuracy, precision (+ recall/F1), latency (p50/p95), hallucinations, cost and
per-case regressions against ``baseline.json``. Used by pytest gates, Promptfoo and DeepEval runners, and
``scripts/run_ai_evals.py``.
"""

import json
import statistics
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from insurance_ai.claim_classification import ClaimClassificationAgent, ClaimClassificationInput
from insurance_ai.claim_classification.agent import ungrounded_evidence
from insurance_ai.claim_decision import ClaimDecisionAgent, ClaimDecisionInput
from insurance_ai.claim_decision import conditions as decision_conditions
from insurance_ai.coverage_check import CoverageCheckAgent, CoverageCheckInput, PolicyClause
from insurance_ai.document_validation import DocumentValidationAgent, DocumentValidationInput
from insurance_ai.document_validation.agent import ungrounded_fields
from insurance_ai.fraud_detection import FraudAssessmentInput, FraudDetectionAgent, FraudThresholds
from insurance_ai.fraud_detection.agent import flag_conditions
from insurance_ai.policy_assistant import PolicyAssistantAgent
from insurance_ai.policy_assistant.agent import promises_decision
from policy_service.domain.assistant import ChatRole, ChatTurn, retrieval_query
from policy_service.infrastructure.assistant import AgentPolicyAssistant
from policy_service.infrastructure.wordings import Bm25WordingIndex  # RAG retrieval lives in policy-service

AI_ROOT = Path(__import__("insurance_ai").__file__).parent
EVALS_DIR = Path(__file__).parent
BASELINE_PATH = EVALS_DIR / "baseline.json"
REPORTS_DIR = EVALS_DIR / "reports"

# Quality gates (mirror skill.md §12). Latency budget applies to the deterministic rules backend.
GATES: dict[str, dict[str, float]] = {
    "claim_classification": {"accuracy": 0.85, "precision": 0.80, "p95_latency_ms": 50, "hallucination_rate": 0.0},
    "fraud_detection": {"accuracy": 0.85, "precision": 0.80, "p95_latency_ms": 50, "hallucination_rate": 0.0},
    "document_validation": {"accuracy": 0.90, "precision": 0.90, "p95_latency_ms": 50, "hallucination_rate": 0.0},
    "coverage_check": {
        "accuracy": 0.85,
        "precision": 0.80,
        "retrieval_recall": 0.90,
        "p95_latency_ms": 50,
        "hallucination_rate": 0.0,
    },
    "claim_decision": {"accuracy": 0.90, "precision": 0.90, "p95_latency_ms": 50, "hallucination_rate": 0.0},
    "policy_assistant": {
        "accuracy": 0.85,
        "precision": 0.80,
        "retrieval_recall": 0.90,
        "p95_latency_ms": 50,
        "hallucination_rate": 0.0,
    },
}


# ---------------------------------------------------------------------------------------------- metrics
def accuracy(y_true: list[Any], y_pred: list[Any]) -> float:
    return sum(t == p for t, p in zip(y_true, y_pred, strict=True)) / len(y_true) if y_true else 0.0


def precision(y_true: list[Any], y_pred: list[Any], positive: Any) -> float:
    predicted = [t for t, p in zip(y_true, y_pred, strict=True) if p == positive]
    return sum(t == positive for t in predicted) / len(predicted) if predicted else 1.0


def recall(y_true: list[Any], y_pred: list[Any], positive: Any) -> float:
    actual = [p for t, p in zip(y_true, y_pred, strict=True) if t == positive]
    return sum(p == positive for p in actual) / len(actual) if actual else 1.0


def f1(p: float, r: float) -> float:
    return 2 * p * r / (p + r) if p + r else 0.0


def macro_precision(y_true: list[Any], y_pred: list[Any]) -> float:
    labels = sorted(set(y_pred), key=str)
    return statistics.fmean(precision(y_true, y_pred, label) for label in labels) if labels else 0.0


def percentile(values: Iterable[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    k = (len(ordered) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


# ---------------------------------------------------------------------------------------------- reports
@dataclass
class CaseResult:
    id: str
    passed: bool  # headline label correct
    strict_pass: bool  # every checked field correct (used for regression tracking)
    expected: dict[str, Any]
    actual: dict[str, Any]
    latency_ms: float
    cost_usd: float
    hallucinated: bool
    guard_violations: list[str] = field(default_factory=list)


@dataclass
class EvalReport:
    component: str
    backend: str
    prompt_version: str
    dataset_version: str
    run_at: str
    metrics: dict[str, float]
    cases: list[CaseResult]
    regressions: list[str] = field(default_factory=list)

    @property
    def failures(self) -> list[str]:
        return [c.id for c in self.cases if not c.passed]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"failures": self.failures}


def load_dataset(component: str) -> dict[str, Any]:
    return json.loads((AI_ROOT / component / "evaluation-dataset.json").read_text(encoding="utf-8"))


def _common_metrics(cases: list[CaseResult]) -> dict[str, float]:
    latencies = [c.latency_ms for c in cases]
    total_cost = sum(c.cost_usd for c in cases)
    return {
        "n": len(cases),
        "p50_latency_ms": round(percentile(latencies, 50), 3),
        "p95_latency_ms": round(percentile(latencies, 95), 3),
        "hallucination_rate": round(sum(c.hallucinated for c in cases) / len(cases), 4),
        "total_cost_usd": round(total_cost, 6),
        "cost_per_1k_usd": round(total_cost / len(cases) * 1000, 4),
        "strict_pass_rate": round(sum(c.strict_pass for c in cases) / len(cases), 4),
    }


# ---------------------------------------------------------------------------------------------- runners
def run_claim_classification(backend: str = "rules", agent: ClaimClassificationAgent | None = None) -> EvalReport:
    dataset = load_dataset("claim_classification")
    agent = agent or ClaimClassificationAgent(backend=backend)
    cases: list[CaseResult] = []
    for case in dataset["cases"]:
        data = ClaimClassificationInput.model_validate(case["input"])
        resp = agent.classify(data)
        out, exp = resp.output, case["expected"]
        actual = {"category": out.category.value, "severity": out.severity.value, "fir_required": out.fir_required}
        hallucinated = bool(ungrounded_evidence(data.description, out.evidence)) or any(
            v.startswith("ungrounded") for v in resp.metadata.guard_violations
        )
        cases.append(
            CaseResult(
                id=case["id"],
                passed=actual["category"] == exp["category"],
                strict_pass=actual == exp,
                expected=exp,
                actual=actual,
                latency_ms=resp.metadata.latency_ms,
                cost_usd=resp.metadata.cost_usd,
                hallucinated=hallucinated,
                guard_violations=resp.metadata.guard_violations,
            )
        )
    y_true = [c.expected["category"] for c in cases]
    y_pred = [c.actual["category"] for c in cases]
    metrics = {
        "accuracy": round(accuracy(y_true, y_pred), 4),
        "precision": round(macro_precision(y_true, y_pred), 4),
        "severity_accuracy": round(
            accuracy([c.expected["severity"] for c in cases], [c.actual["severity"] for c in cases]), 4
        ),
        "fir_accuracy": round(
            accuracy([c.expected["fir_required"] for c in cases], [c.actual["fir_required"] for c in cases]), 4
        ),
    } | _common_metrics(cases)
    return EvalReport(
        "claim_classification",
        agent.backend,
        agent.prompt.version,
        dataset["version"],
        datetime.now(UTC).isoformat(),
        metrics,
        cases,
    )


def run_fraud_detection(backend: str = "rules", agent: FraudDetectionAgent | None = None) -> EvalReport:
    dataset = load_dataset("fraud_detection")
    t = dataset["thresholds"]
    thresholds = FraudThresholds(Decimal(t["amount_threshold"]), int(t["risk_score_threshold"]))
    agent = agent or FraudDetectionAgent(backend=backend, thresholds=thresholds)
    cases: list[CaseResult] = []
    for case in dataset["cases"]:
        data = FraudAssessmentInput.model_validate(case["input"])
        resp = agent.assess(data)
        out, exp = resp.output, case["expected"]
        predicted_fraud = out.risk_score >= thresholds.risk_score_threshold
        actual = {
            "is_fraud": predicted_fraud,
            "flags": sorted(out.flag_codes),
            "requires_manual_review": out.requires_manual_review,
            "risk_score": out.risk_score,
        }
        conditions = flag_conditions(data, thresholds)
        hallucinated = any(conditions[f.code]() is None for f in out.flags) or any(
            v.startswith("ungrounded") for v in resp.metadata.guard_violations
        )
        strict = (
            predicted_fraud == exp["is_fraud"]
            and actual["flags"] == sorted(exp["flags"])
            and out.requires_manual_review == exp["requires_manual_review"]
        )
        cases.append(
            CaseResult(
                id=case["id"],
                passed=predicted_fraud == exp["is_fraud"],
                strict_pass=strict,
                expected=exp,
                actual=actual,
                latency_ms=resp.metadata.latency_ms,
                cost_usd=resp.metadata.cost_usd,
                hallucinated=hallucinated,
                guard_violations=resp.metadata.guard_violations,
            )
        )
    y_true = [c.expected["is_fraud"] for c in cases]
    y_pred = [c.actual["is_fraud"] for c in cases]
    p, r = precision(y_true, y_pred, True), recall(y_true, y_pred, True)
    metrics = {
        "accuracy": round(accuracy(y_true, y_pred), 4),
        "precision": round(p, 4),
        "recall": round(r, 4),
        "f1": round(f1(p, r), 4),
        "flag_exact_match": round(sum(c.actual["flags"] == sorted(c.expected["flags"]) for c in cases) / len(cases), 4),
        "review_decision_accuracy": round(
            accuracy(
                [c.expected["requires_manual_review"] for c in cases],
                [c.actual["requires_manual_review"] for c in cases],
            ),
            4,
        ),
    } | _common_metrics(cases)
    return EvalReport(
        "fraud_detection",
        agent.backend,
        agent.prompt.version,
        dataset["version"],
        datetime.now(UTC).isoformat(),
        metrics,
        cases,
    )


def run_document_validation(backend: str = "rules", agent: DocumentValidationAgent | None = None) -> EvalReport:
    dataset = load_dataset("document_validation")
    agent = agent or DocumentValidationAgent(backend=backend)
    cases: list[CaseResult] = []
    for case in dataset["cases"]:
        data = DocumentValidationInput.model_validate(case["input"])
        resp = agent.validate(data)
        out, exp = resp.output, case["expected"]
        actual = {
            "is_valid": out.is_valid,
            "detected_type": out.detected_type.value if out.detected_type else None,
            "issue_codes": out.issue_codes,
        }
        hallucinated = bool(ungrounded_fields(data.content_text, out.extracted_fields)) or any(
            v.startswith("ungrounded") for v in resp.metadata.guard_violations
        )
        cases.append(
            CaseResult(
                id=case["id"],
                passed=out.is_valid == exp["is_valid"],
                strict_pass=actual == {**exp, "issue_codes": sorted(exp["issue_codes"])},
                expected=exp,
                actual=actual,
                latency_ms=resp.metadata.latency_ms,
                cost_usd=resp.metadata.cost_usd,
                hallucinated=hallucinated,
                guard_violations=resp.metadata.guard_violations,
            )
        )
    # Positive class = "invalid": the action the system takes is rejecting/re-requesting a document.
    y_true = [not c.expected["is_valid"] for c in cases]
    y_pred = [not c.actual["is_valid"] for c in cases]
    p, r = precision(y_true, y_pred, True), recall(y_true, y_pred, True)
    metrics = {
        "accuracy": round(accuracy(y_true, y_pred), 4),
        "precision": round(p, 4),
        "recall": round(r, 4),
        "f1": round(f1(p, r), 4),
        "detected_type_accuracy": round(
            accuracy([c.expected["detected_type"] for c in cases], [c.actual["detected_type"] for c in cases]), 4
        ),
        "issue_code_exact_match": round(
            sum(c.actual["issue_codes"] == sorted(c.expected["issue_codes"]) for c in cases) / len(cases), 4
        ),
    } | _common_metrics(cases)
    return EvalReport(
        "document_validation",
        agent.backend,
        agent.prompt.version,
        dataset["version"],
        datetime.now(UTC).isoformat(),
        metrics,
        cases,
    )


def run_coverage_check(
    backend: str = "rules", agent: CoverageCheckAgent | None = None, index: Bm25WordingIndex | None = None
) -> EvalReport:
    """End-to-end RAG eval: policy-service BM25 retrieval over the packaged wordings, then the agent."""
    dataset = load_dataset("coverage_check")
    agent = agent or CoverageCheckAgent(backend=backend)
    index = index or Bm25WordingIndex.from_directory()
    k = int(dataset["top_k"])
    cases: list[CaseResult] = []
    for case in dataset["cases"]:
        raw = case["input"]
        start = time.perf_counter()
        retrieved = index.search(raw["policy_type"], raw["description"], raw["category"], k)
        retrieval_ms = (time.perf_counter() - start) * 1000
        clauses = [
            PolicyClause(
                clause_id=p.clause.clause_id,
                section=p.clause.section.value,
                title=p.clause.title,
                text=p.clause.text,
                categories=list(p.clause.categories),
                triggers=list(p.clause.triggers),
                excludes_categories=list(p.clause.excludes_categories),
            )
            for p in retrieved.passages
        ]
        data = CoverageCheckInput.model_validate(raw | {"clauses": clauses})
        resp = agent.assess(data)
        out, exp = resp.output, case["expected"]
        retrieved_ids = [c.clause_id for c in clauses]
        actual = {
            "verdict": out.verdict.value,
            "exclusions_triggered": sorted(out.exclusions_triggered),
            "retrieved": retrieved_ids,
        }
        hallucinated = (
            not set(out.cited_clauses) <= set(retrieved_ids)
            or bool(ungrounded_evidence(data.description, out.evidence))
            or any(v.startswith(("ungrounded", "uncited", "invalid_exclusion")) for v in resp.metadata.guard_violations)
        )
        recalled = set(exp["must_retrieve"]) <= set(retrieved_ids)
        cases.append(
            CaseResult(
                id=case["id"],
                passed=actual["verdict"] == exp["verdict"],
                strict_pass=actual["verdict"] == exp["verdict"]
                and actual["exclusions_triggered"] == sorted(exp["exclusions_triggered"])
                and recalled,
                expected=exp,
                actual=actual | {"recalled": recalled},
                latency_ms=round(resp.metadata.latency_ms + retrieval_ms, 3),
                cost_usd=resp.metadata.cost_usd,
                hallucinated=hallucinated,
                guard_violations=resp.metadata.guard_violations,
            )
        )
    y_true = [c.expected["verdict"] for c in cases]
    y_pred = [c.actual["verdict"] for c in cases]
    metrics = {
        "accuracy": round(accuracy(y_true, y_pred), 4),
        "precision": round(macro_precision(y_true, y_pred), 4),
        "retrieval_recall": round(sum(c.actual["recalled"] for c in cases) / len(cases), 4),
        "exclusion_exact_match": round(
            sum(c.actual["exclusions_triggered"] == sorted(c.expected["exclusions_triggered"]) for c in cases)
            / len(cases),
            4,
        ),
    } | _common_metrics(cases)
    return EvalReport(
        "coverage_check",
        agent.backend,
        agent.prompt.version,
        dataset["version"],
        datetime.now(UTC).isoformat(),
        metrics,
        cases,
    )


def run_policy_assistant(
    backend: str = "rules", agent: PolicyAssistantAgent | None = None, index: Bm25WordingIndex | None = None
) -> EvalReport:
    """End-to-end RAG chat eval (POL-BR-30..33): policy-service retrieval + the agent through policy-service's adapter.

    accuracy = answered flag right and every required clause cited; precision = citation precision (cited clauses
    that are relevant); hallucination = a cited clause that was not retrieved, or a promised claim outcome.
    """
    dataset = load_dataset("policy_assistant")
    adapter = AgentPolicyAssistant(backend)
    if agent is not None:
        adapter._agent = agent
    index = index or Bm25WordingIndex.from_directory()
    k = int(dataset["top_k"])
    cases: list[CaseResult] = []
    precisions: list[float] = []
    for case in dataset["cases"]:
        raw, exp = case["input"], case["expected"]
        history = tuple(ChatTurn(ChatRole(h["role"]), h["content"]) for h in raw["history"])
        start = time.perf_counter()
        retrieved = index.search(raw["policy_type"], retrieval_query(raw["question"], history), None, k)
        draft = adapter.answer(
            question=raw["question"],
            history=history,
            policy_type=raw["policy_type"],
            passages=retrieved.passages,
            audit_resource=("policy_type", raw["policy_type"]),
        )
        latency_ms = (time.perf_counter() - start) * 1000
        retrieved_ids = [p.clause.clause_id for p in retrieved.passages]
        cited = list(draft.cited_clause_ids)
        if cited:
            precisions.append(sum(c in exp["relevant"] for c in cited) / len(cited))
        recalled = set(exp["must_cite"]) <= set(retrieved_ids)
        passed = draft.answered == exp["answered"] and set(exp["must_cite"]) <= set(cited)
        cases.append(
            CaseResult(
                id=case["id"],
                passed=passed,
                strict_pass=passed and recalled and set(cited) <= set(exp["relevant"]),
                expected=exp,
                actual={"answered": draft.answered, "cited": cited, "retrieved": retrieved_ids, "recalled": recalled},
                latency_ms=round(latency_ms, 3),
                cost_usd=draft.cost_usd,
                hallucinated=not set(cited) <= set(retrieved_ids)
                or promises_decision(draft.answer)
                or any(v.startswith("uncited") for v in draft.guard_violations),
                guard_violations=list(draft.guard_violations),
            )
        )
    metrics = {
        "accuracy": round(sum(c.passed for c in cases) / len(cases), 4),
        "precision": round(statistics.fmean(precisions), 4) if precisions else 0.0,
        "retrieval_recall": round(sum(c.actual["recalled"] for c in cases) / len(cases), 4),
        "answered_accuracy": round(
            accuracy([c.expected["answered"] for c in cases], [c.actual["answered"] for c in cases]), 4
        ),
    } | _common_metrics(cases)
    return EvalReport(
        "policy_assistant",
        adapter.backend,
        adapter._agent.prompt.version,
        dataset["version"],
        datetime.now(UTC).isoformat(),
        metrics,
        cases,
    )


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Case input over the dataset defaults; nested objects merge, None / lists replace."""
    out = dict(base)
    for key, value in override.items():
        out[key] = _merge(base[key], value) if isinstance(value, dict) and isinstance(base.get(key), dict) else value
    return out


def run_claim_decision(backend: str = "rules", agent: ClaimDecisionAgent | None = None) -> EvalReport:
    dataset = load_dataset("claim_decision")
    agent = agent or ClaimDecisionAgent(backend=backend)
    cases: list[CaseResult] = []
    for case in dataset["cases"]:
        data = ClaimDecisionInput.model_validate(_merge(dataset["defaults"], case["input"]))
        resp = agent.recommend(data)
        out, exp = resp.output, case["expected"]
        codes = sorted({r.code.value for r in out.reasons})
        supported = {r.code for r in decision_conditions(data)[0]}
        actual = {"recommendation": out.recommendation.value, "reason_codes": codes}
        cases.append(
            CaseResult(
                id=case["id"],
                passed=actual["recommendation"] == exp["recommendation"],
                strict_pass=actual["recommendation"] == exp["recommendation"]
                and set(exp["reasons_include"]) <= set(codes),
                expected=exp,
                actual=actual,
                latency_ms=resp.metadata.latency_ms,
                cost_usd=resp.metadata.cost_usd,
                hallucinated=any(r.code not in supported for r in out.reasons)
                or any(v.startswith("unsupported_reason") for v in resp.metadata.guard_violations),
                guard_violations=resp.metadata.guard_violations,
            )
        )
    y_true = [c.expected["recommendation"] for c in cases]
    y_pred = [c.actual["recommendation"] for c in cases]
    metrics = {
        "accuracy": round(accuracy(y_true, y_pred), 4),
        "precision": round(macro_precision(y_true, y_pred), 4),
        "reject_precision": round(precision(y_true, y_pred, "REJECT"), 4),
        "reject_recall": round(recall(y_true, y_pred, "REJECT"), 4),
        "reason_recall": round(
            sum(set(c.expected["reasons_include"]) <= set(c.actual["reason_codes"]) for c in cases) / len(cases), 4
        ),
    } | _common_metrics(cases)
    return EvalReport(
        "claim_decision",
        agent.backend,
        agent.prompt.version,
        dataset["version"],
        datetime.now(UTC).isoformat(),
        metrics,
        cases,
    )


RUNNERS: dict[str, Callable[..., EvalReport]] = {
    "claim_classification": run_claim_classification,
    "fraud_detection": run_fraud_detection,
    "document_validation": run_document_validation,
    "coverage_check": run_coverage_check,
    "claim_decision": run_claim_decision,
    "policy_assistant": run_policy_assistant,
}


# ---------------------------------------------------------------------------------------------- baseline
def load_baseline(path: Path = BASELINE_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def find_regressions(report: EvalReport, baseline: dict[str, Any]) -> list[str]:
    """Cases that strictly passed in the baseline (same backend) but no longer do, plus headline metric drops."""
    entry = baseline.get(report.component, {}).get(report.backend)
    if not entry:
        return []
    now_passing = {c.id for c in report.cases if c.strict_pass}
    regressions = sorted(set(entry["strict_passing_cases"]) - now_passing)
    for metric in ("accuracy", "precision"):
        if report.metrics[metric] + 1e-9 < entry["metrics"][metric]:
            regressions.append(f"metric:{metric} {entry['metrics'][metric]} -> {report.metrics[metric]}")
    return regressions


def baseline_entry(report: EvalReport) -> dict[str, Any]:
    return {
        "prompt_version": report.prompt_version,
        "dataset_version": report.dataset_version,
        "recorded_at": report.run_at,
        "metrics": {k: report.metrics[k] for k in ("accuracy", "precision")},
        "strict_passing_cases": sorted(c.id for c in report.cases if c.strict_pass),
    }


def write_report(report: EvalReport, directory: Path = REPORTS_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{report.component}.{report.backend}.json"
    path.write_text(json.dumps(report.to_dict(), indent=2, default=str), encoding="utf-8")
    return path
