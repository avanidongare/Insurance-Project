"""Record the current AI eval results as the regression baseline (tests/ai-evals/baseline.json).

The baseline may only move up automatically. Lowering a headline metric or dropping a previously passing case
requires ``--allow-lower "<reason>"`` and the reason is stored in the file for review.

    python scripts/update_ai_baseline.py
    python scripts/update_ai_baseline.py --allow-lower "dataset v1.1 adds 6 harder paraphrase cases"
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "shared"), str(ROOT / "services" / "policy-service"), str(ROOT / "tests" / "ai-evals")]

from eval_harness import BASELINE_PATH, RUNNERS, baseline_entry, find_regressions, load_baseline  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", default="rules", choices=["rules", "claude"])
    parser.add_argument("--allow-lower", metavar="REASON", default=None)
    args = parser.parse_args()

    baseline = load_baseline()
    for name, runner in RUNNERS.items():
        report = runner(backend=args.backend)
        regressions = find_regressions(report, baseline)
        if regressions and not args.allow_lower:
            print(f"refusing to lower baseline for {name}: {regressions}. Use --allow-lower REASON.")
            return 1
        entry = baseline_entry(report)
        if regressions:
            entry["lowered_reason"] = args.allow_lower
        baseline.setdefault(name, {})[args.backend] = entry
        print(
            f"{name}: accuracy={entry['metrics']['accuracy']} precision={entry['metrics']['precision']} "
            f"strict_passing={len(entry['strict_passing_cases'])}"
        )
    baseline["_updated_at"] = datetime.now(UTC).isoformat()
    BASELINE_PATH.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {BASELINE_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
