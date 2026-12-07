"""Pure upload rules: content sniffing and filename sanitising (DOC-BR-04, DOC-BR-05)."""

import re
import unicodedata
from enum import StrEnum


class DocType(StrEnum):
    FIR = "FIR"
    DRIVING_LICENCE = "DRIVING_LICENCE"
    REGISTRATION_CERTIFICATE = "REGISTRATION_CERTIFICATE"
    REPAIR_ESTIMATE = "REPAIR_ESTIMATE"
    INVOICE = "INVOICE"
    PHOTO = "PHOTO"
    OTHER = "OTHER"
    ACCIDENT_REPORT = "ACCIDENT_REPORT"  # v1.1 (DOC-BR-08)
    MEDICAL_REPORT = "MEDICAL_REPORT"
    HOSPITAL_BILL = "HOSPITAL_BILL"
    DISCHARGE_SUMMARY = "DISCHARGE_SUMMARY"


MEDICAL_DOC_TYPES = frozenset({DocType.MEDICAL_REPORT, DocType.HOSPITAL_BILL, DocType.DISCHARGE_SUMMARY})  # DOC-BR-16


class ValidationStatus(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"
    PENDING = "PENDING"
    NOT_REQUIRED = "NOT_REQUIRED"


# (magic prefix, content type, extension) — DOC-BR-04
_SIGNATURES: tuple[tuple[bytes, str, str], ...] = (
    (b"%PDF-", "application/pdf", "pdf"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
)
EXTENSION_FOR = {content_type: ext for _, content_type, ext in _SIGNATURES}
MAX_FILENAME_LENGTH = 255


def sniff_content_type(data: bytes) -> str | None:
    """Detect the real type from leading bytes; the client's name and Content-Type are never trusted."""
    for magic, content_type, _ in _SIGNATURES:
        if data.startswith(magic):
            return content_type
    return None


def sanitize_filename(raw: str | None) -> str:
    """Keep only a display name: basename, no control/format characters, bounded length (DOC-BR-05)."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in unicodedata.normalize("NFC", name) if unicodedata.category(c)[0] != "C")
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name or "document")[:MAX_FILENAME_LENGTH]
