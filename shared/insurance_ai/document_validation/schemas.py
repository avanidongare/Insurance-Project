from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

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


class DocumentExtraction(BaseModel):
    """What the LLM backend is allowed to return (no validity decision)."""

    model_config = ConfigDict(extra="forbid")

    detected_type: DocumentType
    extracted_fields: dict[str, str] = Field(default_factory=dict)


class DocumentValidation(BaseModel):
    is_valid: bool
    detected_type: DocumentType | None
    extracted_fields: dict[str, str]
    issues: list[DocumentIssue]

    @property
    def issue_codes(self) -> list[str]:
        return sorted({str(i.code) for i in self.issues})
