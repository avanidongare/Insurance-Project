from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from insurance_ai.claim_classification.schemas import ClaimCategory


class ClauseSection(StrEnum):
    COVER = "COVER"
    EXCLUSION = "EXCLUSION"
    CONDITION = "CONDITION"
    DEDUCTIBLE = "DEDUCTIBLE"


class CoverageVerdict(StrEnum):
    LIKELY_COVERED = "LIKELY_COVERED"
    LIKELY_NOT_COVERED = "LIKELY_NOT_COVERED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class PolicyClause(BaseModel):
    """One retrieved policy-wording clause (the RAG context). Shape of policy-service's search passages."""

    model_config = ConfigDict(extra="ignore")  # e.g. the retriever's `score`

    clause_id: str = Field(pattern=r"^[A-Z0-9-]{1,20}$")
    section: ClauseSection
    title: str = Field(max_length=120)
    text: str = Field(max_length=2000)
    categories: list[ClaimCategory] = Field(default_factory=list)
    triggers: list[str] = Field(default_factory=list)
    excludes_categories: list[ClaimCategory] = Field(default_factory=list)


class CoverageCheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=5000)
    category: ClaimCategory | None = None
    policy_type: Literal["COMPREHENSIVE", "THIRD_PARTY"] = "COMPREHENSIVE"
    claim_amount: Decimal = Field(ge=0, decimal_places=2)
    clauses: list[PolicyClause] = Field(default_factory=list, max_length=12)


class CoverageAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: CoverageVerdict
    confidence: float = Field(ge=0, le=1)
    cited_clauses: list[str] = Field(default_factory=list, max_length=12)
    exclusions_triggered: list[str] = Field(default_factory=list, max_length=12)
    evidence: list[str] = Field(default_factory=list, max_length=10)
    rationale: str = Field(max_length=500)
