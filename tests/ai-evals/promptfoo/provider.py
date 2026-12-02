"""Promptfoo Python provider: runs an insurance_ai agent on a dataset case.

Configured per component in ``<component>.yaml``:

    providers:
      - id: file://provider.py
        config: {component: claim_classification, backend: rules}

The rendered prompt is ignored; the case input arrives as ``vars.input_json``.
"""

import json
import sys
from pathlib import Path
from typing import Any

_SHARED = Path(__file__).resolve().parents[3] / "shared"
if str(_SHARED) not in sys.path:
    sys.path.insert(0, str(_SHARED))

from insurance_ai.claim_classification import ClaimClassificationAgent, ClaimClassificationInput  # noqa: E402
from insurance_ai.document_validation import DocumentValidationAgent, DocumentValidationInput  # noqa: E402
from insurance_ai.fraud_detection import FraudAssessmentInput, FraudDetectionAgent, FraudThresholds  # noqa: E402


def _run(component: str, backend: str, case_input: dict[str, Any]) -> tuple[dict[str, Any], Any]:
    if component == "claim_classification":
        resp = ClaimClassificationAgent(backend).classify(ClaimClassificationInput.model_validate(case_input))
        return resp.output.model_dump(mode="json"), resp.metadata
    if component == "fraud_detection":
        resp = FraudDetectionAgent(backend, FraudThresholds()).assess(FraudAssessmentInput.model_validate(case_input))
        out = resp.output.model_dump(mode="json")
        out["flag_codes"] = sorted(resp.output.flag_codes)
        return out, resp.metadata
    if component == "document_validation":
        resp = DocumentValidationAgent(backend).validate(DocumentValidationInput.model_validate(case_input))
        out = resp.output.model_dump(mode="json")
        out["issue_codes"] = resp.output.issue_codes
        return out, resp.metadata
    raise ValueError(f"unknown component {component}")


def call_api(prompt: str, options: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    config = options.get("config", {})
    case_input = json.loads(context["vars"]["input_json"])
    try:
        output, meta = _run(config["component"], config.get("backend", "rules"), case_input)
    except Exception as exc:  # surfaced as a failed test, not a crash
        return {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "output": json.dumps(output),
        "cost": meta.cost_usd,
        "tokenUsage": {
            "prompt": meta.input_tokens,
            "completion": meta.output_tokens,
            "total": meta.input_tokens + meta.output_tokens,
        },
        "metadata": {
            "latency_ms": meta.latency_ms,
            "prompt_version": meta.prompt_version,
            "guard_violations": meta.guard_violations,
        },
    }
