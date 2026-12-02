"""Run all AI evaluation harnesses, print a summary table and write JSON reports.

    python scripts/run_ai_evals.py                 # rules backend (free, deterministic)
    python scripts/run_ai_evals.py --backend claude  # live model (needs ANTHROPIC_API_KEY; costs money)

Exit code 1 if any gate fails or any regression vs tests/ai-evals/baseline.json is found.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "shared"), str(ROOT / "services" / "policy-service"), str(ROOT / "tests" / "ai-evals")]

from eval_harness import GATES, RUNNERS, find_regressions, load_baseline, write_report  # noqa: E402

COLUMNS = ("accuracy", "precision", "p95_latency_ms", "hallucination_rate", "cost_per_1k_usd")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", default="rules", choices=["rules", "claude"])
    args = parser.parse_args()

    baseline = load_baseline()
    failed = False
    print(f"{'component':<22}" + "".join(f"{c:>20}" for c in COLUMNS) + f"{'regressions':>14}")
    for name, runner in RUNNERS.items():
        report = runner(backend=args.backend)
        report.regressions = find_regressions(report, baseline)
        path = write_report(report)
        gates = GATES[name]
        problems = [m for m in ("accuracy", "precision") if report.metrics[m] < gates[m]]
        if args.backend == "rules" and report.metrics["p95_latency_ms"] >= gates["p95_latency_ms"]:
            problems.append("latency")
        if args.backend == "rules" and report.metrics["hallucination_rate"] > gates["hallucination_rate"]:
            problems.append("hallucinations")
        if report.regressions:
            problems.append("regressions")
        failed |= bool(problems)
        row = f"{name:<22}" + "".join(f"{report.metrics[c]:>20}" for c in COLUMNS)
        print(row + f"{len(report.regressions):>14}" + (f"   FAIL {problems}" if problems else "   ok"))
        if report.failures:
            print(f"{'':<22}known failures: {', '.join(report.failures)}   report: {path.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
