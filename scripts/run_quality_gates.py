"""Run the CI quality gates locally, in pipeline order. Stops at the first failing stage.

python scripts/run_quality_gates.py              # stages 1-6 (Docker build skipped unless --docker)
python scripts/run_quality_gates.py --docker     # include stage 7
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
SERVICES = sorted(d for d in (ROOT / "services").iterdir() if (d / "Dockerfile").exists())


def _service_tests(kind: str) -> list[str]:
    return [str((svc / "tests" / kind).relative_to(ROOT)) for svc in SERVICES if (svc / "tests" / kind).is_dir()]


def stages(include_docker: bool) -> list[tuple[str, list[list[str]]]]:
    plan = [
        ("1 Lint", [[PY, "-m", "ruff", "check", "."], [PY, "-m", "ruff", "format", "--check", "."]]),
        ("2 Unit tests", [[PY, "-m", "pytest", "-q", *_service_tests("unit"), "tests/unit"]]),
        (
            "3 Integration tests",
            [[PY, "-m", "pytest", "-q", *_service_tests("integration"), "tests/integration"]],
        ),
        ("4 API contract tests", [[PY, "-m", "pytest", "-q", "tests/api-contract", "tests/performance"]]),
        (
            "5 Harness evaluation tests",
            [
                [PY, "-m", "pytest", "-q", "tests/ai-evals"],
                [PY, "scripts/run_ai_evals.py"],
                [PY, "scripts/export_promptfoo_tests.py", "--check"],
            ],
        ),
    ]
    security: list[list[str]] = []
    if shutil.which("bandit"):
        security.append(["bandit", "-q", "-r", "shared", "services", "-x", "*/tests/*", "-ll"])
    if shutil.which("pip-audit"):
        security += [["pip-audit", "-r", str(svc.relative_to(ROOT) / "requirements.txt")] for svc in SERVICES]
        security.append(["pip-audit", "-r", str(Path("web") / "requirements.txt")])  # web UI container
    plan.append(("6 Security scan", security))
    if include_docker:
        builds = [
            ["docker", "build", "-f", f"services/{svc.name}/Dockerfile", "-t", f"insurance/{svc.name}:local", "."]
            for svc in SERVICES
        ]
        plan.append(("7 Docker build", builds))
    return plan


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--docker", action="store_true")
    args = parser.parse_args()
    for name, commands in stages(args.docker):
        print(f"\n=== {name}")
        if not commands:
            print("    skipped (tools not installed: pip install bandit pip-audit)")
            continue
        for cmd in commands:
            print("    $", " ".join(cmd))
            if subprocess.run(cmd, cwd=ROOT, check=False).returncode != 0:
                print(f"\nFAILED at stage: {name}")
                return 1
    print("\nAll quality gates passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
