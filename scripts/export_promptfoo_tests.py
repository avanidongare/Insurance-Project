"""Generate Promptfoo test files from the AI evaluation datasets (single source of truth).

python scripts/export_promptfoo_tests.py          # write tests/ai-evals/promptfoo/generated/*.yaml
python scripts/export_promptfoo_tests.py --check  # CI: fail if generated files are stale
"""

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ROOT / "shared" / "insurance_ai"
OUT = ROOT / "tests" / "ai-evals" / "promptfoo" / "generated"


def _js_eq(path: str, value: object) -> dict:
    # Compact separators so the literal matches JavaScript's JSON.stringify output ("[\"A\",\"B\"]").
    expected_js_literal = json.dumps(json.dumps(value, separators=(",", ":")))
    return {
        "type": "javascript",
        "value": f"JSON.stringify(JSON.parse(output).{path}) === {expected_js_literal}",
        "metric": path,
    }


def assertions(component: str, expected: dict) -> list[dict]:
    checks: list[dict] = [{"type": "is-json"}, {"type": "cost", "threshold": 0.05}]
    if component == "claim_classification":
        checks += [
            _js_eq("category", expected["category"]),
            _js_eq("severity", expected["severity"]),
            _js_eq("fir_required", expected["fir_required"]),
        ]
    elif component == "fraud_detection":
        checks += [
            {
                "type": "javascript",
                "metric": "is_fraud",
                "value": f"(JSON.parse(output).risk_score >= 70) === {json.dumps(expected['is_fraud'])}",
            },
            _js_eq("flag_codes", sorted(expected["flags"])),
            _js_eq("requires_manual_review", expected["requires_manual_review"]),
        ]
    else:
        checks += [
            _js_eq("is_valid", expected["is_valid"]),
            _js_eq("detected_type", expected["detected_type"]),
            _js_eq("issue_codes", sorted(expected["issue_codes"])),
        ]
    return checks


def build(component: str) -> str:
    dataset = json.loads((DATASETS / component / "evaluation-dataset.json").read_text(encoding="utf-8"))
    tests = [
        {
            "description": f"{case['id']} {' '.join(case.get('tags', []))}".strip(),
            "vars": {"input_json": json.dumps(case["input"])},
            "assert": assertions(component, case["expected"]),
        }
        for case in dataset["cases"]
    ]
    header = f"# GENERATED from shared/insurance_ai/{component}/evaluation-dataset.json — do not edit.\n"
    return header + yaml.safe_dump(tests, sort_keys=False, allow_unicode=True, width=1000)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    stale = []
    for component in ("claim_classification", "fraud_detection", "document_validation"):
        path, content = OUT / f"{component}.yaml", build(component)
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(path.name)
        else:
            path.write_text(content, encoding="utf-8")
            print(f"wrote {path.relative_to(ROOT)}")
    if stale:
        print(f"stale promptfoo tests: {stale}; run scripts/export_promptfoo_tests.py")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
