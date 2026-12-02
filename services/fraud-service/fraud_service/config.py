from decimal import Decimal
from typing import Literal

from pydantic import Field

from fraud_service import SERVICE_NAME
from insurance_shared.config import BaseServiceSettings


class FraudSettings(BaseServiceSettings):
    service_name: str = SERVICE_NAME
    database_url: str = "sqlite:///./data/fraud.db"

    # BR-04 / FRD-BR-03: must match claim-service's FRAUD_REVIEW_AMOUNT_THRESHOLD (same env var in deployment).
    fraud_review_amount_threshold: Decimal = Field(default=Decimal("100000.00"), gt=0)
    fraud_risk_score_threshold: int = Field(default=70, ge=1, le=100)

    ai_backend: Literal["rules", "claude"] = "rules"

    consumer_queue: str = "fraud-service.events"
    consumer_max_attempts: int = Field(default=3, ge=1, le=10)
