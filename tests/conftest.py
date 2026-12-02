"""Cross-cutting fixtures for tests/ (contract, integration, performance)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from customer_service.config import CustomerSettings
from customer_service.main import create_app as create_customer_app
from policy_service.config import PolicySettings
from policy_service.main import create_app as create_policy_app

REPO_ROOT = Path(__file__).resolve().parents[1]
ADMIN_EMAIL = "admin@insurer.example.com"
ADMIN_PASSWORD = "Admin-Pass-123"


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def customer_client(tmp_path: Path) -> Iterator[TestClient]:
    settings = CustomerSettings(
        env="test",
        database_url=f"sqlite:///{(tmp_path / 'customer.db').as_posix()}",
        password_hash_iterations=1_000,
        bootstrap_admin_email=ADMIN_EMAIL,
        bootstrap_admin_password=ADMIN_PASSWORD,
        log_level="WARNING",
    )
    with TestClient(create_customer_app(settings)) as client:
        yield client


@pytest.fixture
def policy_client(tmp_path: Path) -> Iterator[TestClient]:
    """Same JWT issuer/audience/secret defaults as customer-service, so its tokens are accepted (AC-POL-18)."""
    settings = PolicySettings(
        env="test",
        database_url=f"sqlite:///{(tmp_path / 'policy.db').as_posix()}",
        expiry_sweep_interval_seconds=0,
        log_level="WARNING",
    )
    with TestClient(create_policy_app(settings)) as client:
        yield client


@pytest.fixture
def claim_client(tmp_path: Path, policy_client: TestClient) -> Iterator[TestClient]:
    """claim-service whose policy lookups go over HTTP to the in-process policy-service, with a real SYSTEM token."""
    from claim_service.config import ClaimSettings
    from claim_service.infrastructure.coverage import HttpWordingRetriever, RagCoverageChecker
    from claim_service.infrastructure.policy_gateway import HttpPolicyGateway
    from claim_service.main import create_app as create_claim_app
    from insurance_ai.coverage_check import CoverageCheckAgent
    from insurance_shared.security import ServiceTokenProvider, TokenService, TokenSettings

    settings = ClaimSettings(
        env="test", database_url=f"sqlite:///{(tmp_path / 'claim.db').as_posix()}", log_level="WARNING"
    )
    tokens = TokenService(TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience))
    gateway = HttpPolicyGateway(
        "http://testserver", ServiceTokenProvider(tokens, "claim-service"), client=policy_client
    )
    # FR-CLM-07: coverage retrieval also goes over HTTP to the same in-process policy-service.
    coverage = RagCoverageChecker(
        HttpWordingRetriever("http://testserver", ServiceTokenProvider(tokens, "claim-service"), client=policy_client),
        CoverageCheckAgent(backend="rules"),
    )
    with TestClient(create_claim_app(settings, policy_gateway=gateway, coverage_checker=coverage)) as client:
        yield client


@pytest.fixture
def document_client(tmp_path: Path) -> Iterator[TestClient]:
    from document_service.config import DocumentSettings
    from document_service.main import create_app as create_document_app

    settings = DocumentSettings(
        env="test",
        database_url=f"sqlite:///{(tmp_path / 'document.db').as_posix()}",
        document_root=str(tmp_path / "documents"),
        log_level="WARNING",
    )
    with TestClient(create_document_app(settings)) as client:
        yield client


@pytest.fixture
def fraud_client(tmp_path: Path) -> Iterator[TestClient]:
    from fraud_service.config import FraudSettings
    from fraud_service.main import create_app as create_fraud_app

    settings = FraudSettings(
        env="test", database_url=f"sqlite:///{(tmp_path / 'fraud.db').as_posix()}", log_level="WARNING"
    )
    with TestClient(create_fraud_app(settings)) as client:
        yield client


@pytest.fixture
def notification_client(tmp_path: Path) -> Iterator[TestClient]:
    from notification_service.config import NotificationSettings
    from notification_service.main import create_app as create_notification_app

    settings = NotificationSettings(
        env="test", database_url=f"sqlite:///{(tmp_path / 'notification.db').as_posix()}", log_level="WARNING"
    )
    with TestClient(create_notification_app(settings)) as client:
        yield client
