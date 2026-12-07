"""Claim Decision Agent schemas (claim-service CLM-BR-31…33).

The input deliberately carries **no personal identifiers**: no name, contact details, address, date of birth/age or
document text. Customer facts are limited to account status and tenure.
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from insurance_ai.claim_classification.schemas import ClaimCategory
from insurance_ai.coverage_check.schemas import CoverageVerdict
from insurance_ai.document_validation.schemas import DocumentType


class Recommendation(StrEnum):
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    REFER = "REFER"


class ReasonCode(StrEnum):
    # REJECT-grade: the claim would not be payable (CLM-BR-32)
    FRAUD_CONFIRMED = "FRAUD_CONFIRMED"
    COVERAGE_EXCLUSION = "COVERAGE_EXCLUSION"
    # REFER-grade: a human must look before anything is decided
    FRAUD_ASSESSMENT_PENDING = "FRAUD_ASSESSMENT_PENDING"
    FRAUD_REVIEW_PENDING = "FRAUD_REVIEW_PENDING"
    FIR_DOCUMENT_MISSING = "FIR_DOCUMENT_MISSING"
    FIR_DOCUMENT_INVALID = "FIR_DOCUMENT_INVALID"
    MEDICAL_EVIDENCE_MISSING = "MEDICAL_EVIDENCE_MISSING"
    MEDICAL_EVIDENCE_INVALID = "MEDICAL_EVIDENCE_INVALID"
    ACCIDENT_REPORT_MISSING = "ACCIDENT_REPORT_MISSING"
    ACCIDENT_REPORT_INVALID = "ACCIDENT_REPORT_INVALID"
    OTHER_DOCUMENT_INVALID = "OTHER_DOCUMENT_INVALID"
    CUSTOMER_DEACTIVATED = "CUSTOMER_DEACTIVATED"
    CUSTOMER_PROFILE_UNAVAILABLE = "CUSTOMER_PROFILE_UNAVAILABLE"
    COVERAGE_UNCLEAR = "COVERAGE_UNCLEAR"
    PRIOR_CONFIRMED_FRAUD = "PRIOR_CONFIRMED_FRAUD"
    FREQUENT_PRIOR_CLAIMS = "FREQUENT_PRIOR_CLAIMS"
    # Informational: explain the result, never decide it
    FIR_DOCUMENT_VALID = "FIR_DOCUMENT_VALID"
    MEDICAL_EVIDENCE_VALID = "MEDICAL_EVIDENCE_VALID"
    ACCIDENT_REPORT_VALID = "ACCIDENT_REPORT_VALID"
    LOW_FRAUD_RISK = "LOW_FRAUD_RISK"
    HIGH_FRAUD_RISK = "HIGH_FRAUD_RISK"
    FRAUD_REVIEW_CLEARED = "FRAUD_REVIEW_CLEARED"
    COVERAGE_CONFIRMED = "COVERAGE_CONFIRMED"
    CLEAN_CLAIM_HISTORY = "CLEAN_CLAIM_HISTORY"
    LATE_REPORTING = "LATE_REPORTING"
    HIGH_AMOUNT_RATIO = "HIGH_AMOUNT_RATIO"
    POLICY_CANCELLED_AFTER_INCIDENT = "POLICY_CANCELLED_AFTER_INCIDENT"


REJECT_GRADE = frozenset({ReasonCode.FRAUD_CONFIRMED, ReasonCode.COVERAGE_EXCLUSION})
REFER_GRADE = frozenset(
    {
        ReasonCode.FRAUD_ASSESSMENT_PENDING,
        ReasonCode.FRAUD_REVIEW_PENDING,
        ReasonCode.FIR_DOCUMENT_MISSING,
        ReasonCode.FIR_DOCUMENT_INVALID,
        ReasonCode.MEDICAL_EVIDENCE_MISSING,
        ReasonCode.MEDICAL_EVIDENCE_INVALID,
        ReasonCode.ACCIDENT_REPORT_MISSING,
        ReasonCode.ACCIDENT_REPORT_INVALID,
        ReasonCode.OTHER_DOCUMENT_INVALID,
        ReasonCode.CUSTOMER_DEACTIVATED,
        ReasonCode.CUSTOMER_PROFILE_UNAVAILABLE,
        ReasonCode.COVERAGE_UNCLEAR,
        ReasonCode.PRIOR_CONFIRMED_FRAUD,
        ReasonCode.FREQUENT_PRIOR_CLAIMS,
    }
)


class MissingInformation(StrEnum):
    FIR_DOCUMENT = "FIR_DOCUMENT"
    MEDICAL_DOCUMENT = "MEDICAL_DOCUMENT"
    ACCIDENT_REPORT = "ACCIDENT_REPORT"
    FRAUD_ASSESSMENT = "FRAUD_ASSESSMENT"
    FRAUD_REVIEW = "FRAUD_REVIEW"
    CUSTOMER_PROFILE = "CUSTOMER_PROFILE"
    COVERAGE_ASSESSMENT = "COVERAGE_ASSESSMENT"


class CustomerFacts(BaseModel):
    """Input 1 — account status and tenure only (customer-service CUS-BR-20)."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ACTIVE", "DEACTIVATED"]
    customer_since: date


class PolicyFacts(BaseModel):
    """Input 2 — the policy snapshot taken at submission."""

    model_config = ConfigDict(extra="forbid")

    policy_type: Literal["COMPREHENSIVE", "THIRD_PARTY"]
    start_date: date
    end_date: date
    sum_insured: Decimal = Field(gt=0, decimal_places=2)
    policy_cancelled: bool = False


class DocumentFact(BaseModel):
    """Inputs 3 and 5 — a validation outcome from document-service (never the document's content)."""

    model_config = ConfigDict(extra="forbid")

    doc_type: DocumentType
    is_valid: bool
    issues: list[str] = Field(default_factory=list, max_length=20)


class ClaimHistoryFacts(BaseModel):
    """Input 4 — the customer's other claims."""

    model_config = ConfigDict(extra="forbid")

    total: int = Field(default=0, ge=0)
    last_12_months: int = Field(default=0, ge=0)
    rejected: int = Field(default=0, ge=0)
    confirmed_fraud: int = Field(default=0, ge=0)


class FraudFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk_score: int = Field(ge=0, le=100)
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    flags: list[str] = Field(default_factory=list, max_length=20)
    review_required: bool = False
    review_outcome: Literal["CLEARED", "CONFIRMED_FRAUD"] | None = None
    cleared_for_latest: bool = False  # a CLEARED review of the latest assessment version (CLM-BR-10)


class CoverageFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: CoverageVerdict
    exclusions_triggered: list[str] = Field(default_factory=list, max_length=12)


class ClaimDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_amount: Decimal = Field(gt=0, decimal_places=2)
    incident_date: date
    reported_date: date
    category: ClaimCategory | None = None
    severity: Literal["LOW", "MEDIUM", "HIGH"] | None = None
    injury_involved: bool = False
    fir_required: bool = False
    fir_document_received: bool = False
    late_reported: bool = False
    description: str = Field(min_length=1, max_length=5000)  # untrusted claimant text
    customer: CustomerFacts | None = None  # None = customer-service unavailable
    policy: PolicyFacts
    documents: list[DocumentFact] = Field(default_factory=list, max_length=50)
    history: ClaimHistoryFacts = Field(default_factory=ClaimHistoryFacts)
    fraud: FraudFacts | None = None  # None = not assessed yet
    coverage: CoverageFacts | None = None  # None = not assessed


class DecisionReason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ReasonCode
    detail: str = Field(max_length=200)


class ClaimDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation: Recommendation
    confidence: float = Field(ge=0, le=1)
    reasons: list[DecisionReason] = Field(default_factory=list, max_length=20)
    missing_information: list[MissingInformation] = Field(default_factory=list, max_length=7)
    rationale: str = Field(max_length=500)
