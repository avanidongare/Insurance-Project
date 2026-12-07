from datetime import date
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
ALLOWED_MIME_TYPES = frozenset({"application/pdf", "image/jpeg", "image/png"})


class DocumentType(StrEnum):
    FIR = "FIR"
    DRIVING_LICENCE = "DRIVING_LICENCE"
    REGISTRATION_CERTIFICATE = "REGISTRATION_CERTIFICATE"
    REPAIR_ESTIMATE = "REPAIR_ESTIMATE"
    INVOICE = "INVOICE"
    PHOTO = "PHOTO"
    OTHER = "OTHER"
    ACCIDENT_REPORT = "ACCIDENT_REPORT"
    MEDICAL_REPORT = "MEDICAL_REPORT"
    HOSPITAL_BILL = "HOSPITAL_BILL"
    DISCHARGE_SUMMARY = "DISCHARGE_SUMMARY"


MEDICAL_DOCUMENT_TYPES = frozenset(
    {DocumentType.MEDICAL_REPORT, DocumentType.HOSPITAL_BILL, DocumentType.DISCHARGE_SUMMARY}
)  # DOC-BR-16


class IssueCode(StrEnum):
    UNSUPPORTED_FILE_TYPE = "UNSUPPORTED_FILE_TYPE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    UNREADABLE = "UNREADABLE"
    TYPE_MISMATCH = "TYPE_MISMATCH"
    MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
    DATE_INCONSISTENT = "DATE_INCONSISTENT"
    LICENCE_EXPIRED = "LICENCE_EXPIRED"
    REGISTRATION_MISMATCH = "REGISTRATION_MISMATCH"


REQUIRED_FIELDS: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.FIR: ("fir_number", "police_station", "fir_date"),
    DocumentType.DRIVING_LICENCE: ("dl_number", "valid_till"),
    DocumentType.REGISTRATION_CERTIFICATE: ("registration_number",),
    DocumentType.REPAIR_ESTIMATE: ("total_amount",),
    DocumentType.INVOICE: ("invoice_number", "total_amount"),
    DocumentType.PHOTO: (),
    DocumentType.OTHER: (),
    # DOC-BR-17
    DocumentType.ACCIDENT_REPORT: ("report_number", "accident_date"),
    DocumentType.MEDICAL_REPORT: ("hospital_name", "report_date"),
    DocumentType.HOSPITAL_BILL: ("bill_number", "total_amount"),
    DocumentType.DISCHARGE_SUMMARY: ("hospital_name", "admission_date", "discharge_date"),
}
EXTRACTABLE_FIELDS = (
    "fir_number",
    "police_station",
    "fir_date",
    "dl_number",
    "valid_till",
    "registration_number",
    "chassis_number",
    "invoice_number",
    "total_amount",
    # DOC-BR-17 — identifiers and dates only; clinical details (diagnosis etc.) are never extracted
    "report_number",
    "accident_date",
    "hospital_name",
    "report_date",
    "bill_number",
    "admission_date",
    "discharge_date",
)


class DocumentValidationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    declared_type: DocumentType
    filename: str = Field(max_length=255)
    mime_type: str
    size_bytes: int = Field(ge=0)
    content_text: str = Field(default="", max_length=100_000)
    incident_date: date | None = None
    vehicle_registration: str | None = None


class DocumentIssue(BaseModel):
    code: IssueCode
    message: str
    field: str | None = None


class ExtractedField(BaseModel):
    """One extracted key/value. A closed object, so strict JSON-schema providers (Azure OpenAI) accept it."""

    model_config = ConfigDict(extra="forbid")

    name: Literal[EXTRACTABLE_FIELDS]  # type: ignore[valid-type]
    value: str


class DocumentExtraction(BaseModel):
    """What the LLM backend is allowed to return (no validity decision)."""

    model_config = ConfigDict(extra="forbid")

    detected_type: DocumentType
    extracted_fields: list[ExtractedField] = Field(default_factory=list)

    @field_validator("extracted_fields", mode="before")
    @classmethod
    def _accept_mapping(cls, value: Any) -> Any:
        """Also accept the older {name: value} mapping."""
        return [{"name": k, "value": v} for k, v in value.items()] if isinstance(value, dict) else value

    def fields(self) -> dict[str, str]:
        return {f.name: f.value for f in self.extracted_fields}


class DocumentValidation(BaseModel):
    is_valid: bool
    detected_type: DocumentType | None
    extracted_fields: dict[str, str]
    issues: list[DocumentIssue]

    @property
    def issue_codes(self) -> list[str]:
        return sorted({str(i.code) for i in self.issues})
