import os
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FraudFlagCode(StrEnum):
    EARLY_CLAIM = "EARLY_CLAIM"
    HIGH_AMOUNT_RATIO = "HIGH_AMOUNT_RATIO"
    LATE_REPORTING = "LATE_REPORTING"
    FREQUENT_CLAIMS = "FREQUENT_CLAIMS"
    MISSING_FIR = "MISSING_FIR"
    DUPLICATE_DOCUMENT = "DUPLICATE_DOCUMENT"
    NIGHT_INCIDENT_NO_WITNESS = "NIGHT_INCIDENT_NO_WITNESS"
    INCONSISTENT_DESCRIPTION = "INCONSISTENT_DESCRIPTION"
    ABOVE_REVIEW_THRESHOLD = "ABOVE_REVIEW_THRESHOLD"


FLAG_WEIGHTS: dict[FraudFlagCode, int] = {
    FraudFlagCode.EARLY_CLAIM: 25,
    FraudFlagCode.HIGH_AMOUNT_RATIO: 20,
    FraudFlagCode.LATE_REPORTING: 15,
    FraudFlagCode.FREQUENT_CLAIMS: 20,
    FraudFlagCode.MISSING_FIR: 15,
    FraudFlagCode.DUPLICATE_DOCUMENT: 30,
    FraudFlagCode.NIGHT_INCIDENT_NO_WITNESS: 10,
    FraudFlagCode.INCONSISTENT_DESCRIPTION: 15,
    FraudFlagCode.ABOVE_REVIEW_THRESHOLD: 0,
}


class RiskLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


@dataclass(frozen=True, slots=True)
class FraudThresholds:
    """BR-04: configurable per environment; never supplied by the model."""

    amount_threshold: Decimal = Decimal("100000.00")
    risk_score_threshold: int = 70

    @classmethod
    def from_env(cls) -> "FraudThresholds":
        return cls(
            amount_threshold=Decimal(os.environ.get("FRAUD_REVIEW_AMOUNT_THRESHOLD", "100000.00")),
            risk_score_threshold=int(os.environ.get("FRAUD_RISK_SCORE_THRESHOLD", "70")),
        )


class FraudAssessmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    claim_amount: Decimal = Field(ge=0)
    sum_insured: Decimal = Field(gt=0)
    policy_start_date: date
    incident_date: date
    reported_date: date
    incident_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    prior_claims_12m: int = Field(default=0, ge=0)
    fir_number: str | None = None
    has_witness: bool = False
    duplicate_document: bool = False
    description: str = Field(min_length=1, max_length=5000)
    declared_category: str | None = None  # None -> consistency check skipped


class FraudFlag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: FraudFlagCode
    weight: int = Field(ge=0, le=100)
    reason: str = Field(max_length=300)


class FraudAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    risk_score: int = Field(ge=0, le=100)
    risk_level: RiskLevel
    flags: list[FraudFlag]
    requires_manual_review: bool
    rationale: str = Field(max_length=600)

    @field_validator("flags")
    @classmethod
    def _unique_codes(cls, flags: list[FraudFlag]) -> list[FraudFlag]:
        codes = [f.code for f in flags]
        if len(codes) != len(set(codes)):
            raise ValueError("duplicate flag codes")
        return flags

    @property
    def flag_codes(self) -> set[str]:
        return {str(f.code) for f in self.flags}
