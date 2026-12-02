from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FIR_AMOUNT_THRESHOLD = Decimal("50000.00")  # BR-02: strictly above requires FIR
LOW_SEVERITY_MAX = Decimal("25000.00")
MEDIUM_SEVERITY_MAX = Decimal("100000.00")


class ClaimCategory(StrEnum):
    COLLISION = "COLLISION"
    THEFT = "THEFT"
    FIRE = "FIRE"
    NATURAL_CALAMITY = "NATURAL_CALAMITY"
    VANDALISM = "VANDALISM"
    GLASS_DAMAGE = "GLASS_DAMAGE"
    THIRD_PARTY_LIABILITY = "THIRD_PARTY_LIABILITY"
    OTHER = "OTHER"


class Severity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ClaimClassificationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=5000)
    claim_amount: Decimal = Field(ge=0, decimal_places=2)
    policy_type: Literal["COMPREHENSIVE", "THIRD_PARTY"] = "COMPREHENSIVE"
    fir_number: str | None = Field(default=None, max_length=50)


class ClaimClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: ClaimCategory
    severity: Severity
    fir_required: bool
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(max_length=500)
    evidence: list[str] = Field(default_factory=list, max_length=10)
