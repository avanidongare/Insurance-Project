"""Static enforcement of architecture rules AR-03, AR-04, AR-05 via the import graph."""

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SERVICES = sorted(p for p in (REPO / "services").iterdir() if p.is_dir())

FRAMEWORKS = ("fastapi", "starlette", "sqlalchemy", "pika", "uvicorn")


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def _service_packages() -> list[Path]:
    return [pkg for svc in SERVICES for pkg in svc.iterdir() if (pkg / "domain").is_dir()]


@pytest.mark.parametrize("package", _service_packages(), ids=lambda p: p.name)
def test_domain_layer_is_framework_free(package: Path) -> None:
    """AR-03."""
    for file in (package / "domain").rglob("*.py"):
        for name in _imports(file):
            assert not name.startswith(FRAMEWORKS), f"{file}: domain imports {name}"
            assert ".api" not in name and ".infrastructure" not in name, f"{file}: domain imports {name}"
            assert not name.startswith("insurance_shared.security.fastapi_auth"), file


@pytest.mark.parametrize("package", _service_packages(), ids=lambda p: p.name)
def test_application_layer_has_no_web_or_orm(package: Path) -> None:
    """AR-04."""
    for file in (package / "application").rglob("*.py"):
        for name in _imports(file):
            assert not name.startswith(FRAMEWORKS), f"{file}: application imports {name}"
            assert ".api" not in name and ".infrastructure" not in name, f"{file}: application imports {name}"


def test_shared_kernel_has_no_service_imports() -> None:
    """AR-05: shared/ never depends on a service package."""
    service_pkgs = {pkg.name for pkg in _service_packages()}
    for file in (REPO / "shared").rglob("*.py"):
        for name in _imports(file):
            assert name.split(".")[0] not in service_pkgs, f"{file} imports service package {name}"


def test_every_service_with_code_has_complete_specs_and_dockerfile() -> None:
    """SDD gate: no implementation without the five spec files, tests and a Dockerfile."""
    required_specs = {
        "api-spec.md",
        "business-rules.md",
        "acceptance-criteria.md",
        "test-scenarios.md",
        "database-schema.md",
    }
    for svc in SERVICES:
        has_code = any((pkg / "main.py").exists() for pkg in svc.iterdir() if pkg.is_dir())
        if not has_code:
            continue
        specs = {p.name for p in (svc / "specs").glob("*.md")}
        assert required_specs <= specs, f"{svc.name} missing specs: {required_specs - specs}"
        assert (svc / "Dockerfile").exists(), f"{svc.name} missing Dockerfile"
        assert any((svc / "tests" / "unit").glob("test_*.py")), f"{svc.name} missing unit tests"
        assert any((svc / "tests" / "integration").glob("test_*.py")), f"{svc.name} missing integration tests"
