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
def policy_client(tmp_path: Path, customer_client: TestClient) -> Iterator[TestClient]:
    """Same JWT issuer/audience/secret defaults as customer-service, so its tokens are accepted (AC-POL-18).
    The KYC check (POL-BR-27) goes over HTTP to the in-process customer-service with a real SYSTEM token."""
    from insurance_shared.security import ServiceTokenProvider, TokenService, TokenSettings
    from policy_service.infrastructure.customer_gateway import HttpCustomerKycGateway

    settings = PolicySettings(
        env="test",
        database_url=f"sqlite:///{(tmp_path / 'policy.db').as_posix()}",
        expiry_sweep_interval_seconds=0,
        log_level="WARNING",
    )
    tokens = TokenService(TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience))
    kyc = HttpCustomerKycGateway(
        "http://testserver", ServiceTokenProvider(tokens, "policy-service"), client=customer_client
    )
    with TestClient(create_policy_app(settings, customer_gateway=kyc)) as client:
        yield client


@pytest.fixture
def claim_client(tmp_path: Path, policy_client: TestClient, customer_client: TestClient) -> Iterator[TestClient]:
    """claim-service whose policy (and customer, CLM-BR-31) lookups go over HTTP to the in-process services, with a
    real SYSTEM token."""
    from claim_service.config import ClaimSettings
    from claim_service.infrastructure.coverage import HttpWordingRetriever, RagCoverageChecker
    from claim_service.infrastructure.customer_gateway import HttpCustomerGateway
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
    customers = HttpCustomerGateway(
        "http://testserver", ServiceTokenProvider(tokens, "claim-service"), client=customer_client
    )
    app = create_claim_app(settings, policy_gateway=gateway, coverage_checker=coverage, customer_gateway=customers)
    with TestClient(app) as client:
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


@pytest.fixture
def complete_kyc(customer_client: TestClient):  # type: ignore[no-untyped-def]
    """FR-CUS-06: verify a registered customer's KYC with valid, unique PAN / Aadhaar numbers built from the
    registration payload (POL-BR-27 and CLM-BR-37 block buying and claiming until this is done)."""
    import random

    from customer_service.domain.kyc import verhoeff_check_digit

    def _complete(headers: dict[str, str], registration: dict) -> dict:
        surname = registration["full_name"].split()[-1]
        rng = random.Random()
        pan = f"ABCP{surname[0].upper()}{rng.randint(0, 9999):04d}Z"
        partial = str(rng.randint(2, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(10))
        body = {
            "pan": pan,
            "aadhaar_number": partial + verhoeff_check_digit(partial),
            "name_on_id": registration["full_name"],
            "date_of_birth": registration["date_of_birth"],
        }
        response = customer_client.post("/api/v1/customers/me/kyc", headers=headers, json=body)
        assert response.status_code == 200, response.text
        return response.json()

    return _complete
