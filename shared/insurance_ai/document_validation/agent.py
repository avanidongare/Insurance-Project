"""Document Validation Agent — see agent.md."""

import re
from datetime import date, datetime
from pathlib import Path

from insurance_ai.base import (
    AgentResponse,
    ClaudeJSONClient,
    ResponseMetadata,
    cost_usd,
    load_prompt,
    resolve_backend,
    timed,
    wrap_untrusted,
)
from insurance_ai.document_validation.schemas import (
    ALLOWED_MIME_TYPES,
    EXTRACTABLE_FIELDS,
    MAX_DOCUMENT_BYTES,
    REQUIRED_FIELDS,
    DocumentExtraction,
    DocumentIssue,
    DocumentType,
    DocumentValidation,
    DocumentValidationInput,
    IssueCode,
)

COMPONENT = "document_validation"
_DIR = Path(__file__).parent

TYPE_KEYWORDS: dict[DocumentType, list[tuple[str, int]]] = {
    DocumentType.FIR: [("first information report", 4), ("fir no", 3), ("f.i.r", 3), ("police station", 2)],
    DocumentType.DRIVING_LICENCE: [("driving licence", 4), ("driving license", 4), ("dl no", 3), ("valid till", 1)],
    DocumentType.REGISTRATION_CERTIFICATE: [
        ("registration certificate", 4),
        ("regn", 3),
        ("chassis no", 2),
        ("engine no", 2),
    ],
    DocumentType.REPAIR_ESTIMATE: [("estimate", 3), ("labour", 2), ("workshop", 1), ("garage", 1)],
    DocumentType.INVOICE: [("invoice", 3), ("gstin", 2), ("tax invoice", 2)],
}
_DATE = r"(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})"
FIELD_PATTERNS: dict[str, re.Pattern[str]] = {
    "fir_number": re.compile(r"FIR\s*(?:No\.?|Number)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{2,49})", re.I),
    "police_station": re.compile(r"Police\s+Station\s*[:\-]\s*([A-Za-z][A-Za-z .]{1,60}?)\s*$", re.I | re.M),
    "fir_date": re.compile(rf"\bDate\s*[:\-]\s*{_DATE}", re.I),
    "dl_number": re.compile(r"DL\s*No\.?\s*[:\-]?\s*([A-Z]{2}[\s-]?\d{2}[\s-]?\d{11})", re.I),
    "valid_till": re.compile(rf"Valid\s+Till\s*[:\-]\s*{_DATE}", re.I),
    "registration_number": re.compile(
        r"Regn\.?\s*No\.?\s*[:\-]?\s*([A-Z]{2}[\s-]?\d{1,2}[\s-]?[A-Z]{0,3}[\s-]?\d{4})\b", re.I
    ),
    "chassis_number": re.compile(r"Chassis\s*No\.?\s*[:\-]?\s*([A-Z0-9]{11,17})\b", re.I),
    "invoice_number": re.compile(r"Invoice\s*No\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{1,29})", re.I),
    "total_amount": re.compile(r"Total\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*(\d[\d,]*(?:\.\d{1,2})?)", re.I),
}


def parse_date(value: str) -> date | None:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def normalise_registration(value: str) -> str:
    return re.sub(r"[\s\-]", "", value or "").upper()


def detect_type(text: str) -> DocumentType:
    lowered = text.lower()
    scores = {t: sum(w for kw, w in kws if kw in lowered) for t, kws in TYPE_KEYWORDS.items()}
    best = max(scores.values())
    return DocumentType.OTHER if best == 0 else max(scores, key=lambda t: scores[t])


def extract_fields(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for name, pattern in FIELD_PATTERNS.items():
        match = pattern.search(text)
        if match:
            found[name] = match.group(1).strip()
    return found


def ungrounded_fields(text: str, fields: dict[str, str]) -> list[str]:
    haystack = text.lower()
    return [k for k, v in fields.items() if k not in EXTRACTABLE_FIELDS or not v or v.lower() not in haystack]


class DocumentValidationAgent:
    def __init__(self, backend: str | None = None, llm: ClaudeJSONClient | None = None) -> None:
        self.backend = resolve_backend(backend)
        self.prompt = load_prompt(_DIR)
        self._llm = llm
        if self.backend == "claude" and self._llm is None:
            self._llm = ClaudeJSONClient()

    def validate(self, data: DocumentValidationInput) -> AgentResponse[DocumentValidation]:
        meta = ResponseMetadata(COMPONENT, self.backend, self.prompt.version)
        output, meta.latency_ms = timed(lambda: self._validate(data, meta))
        return AgentResponse(output, meta)

    # ------------------------------------------------------------------ pipeline
    def _validate(self, data: DocumentValidationInput, meta: ResponseMetadata) -> DocumentValidation:
        issues: list[DocumentIssue] = []
        # 1. Deterministic file checks (never delegated to a model).
        if data.mime_type not in ALLOWED_MIME_TYPES:
            issues.append(
                DocumentIssue(
                    code=IssueCode.UNSUPPORTED_FILE_TYPE, message=f"{data.mime_type} is not an allowed file type."
                )
            )
        if data.size_bytes > MAX_DOCUMENT_BYTES:
            issues.append(DocumentIssue(code=IssueCode.FILE_TOO_LARGE, message="File exceeds 10 MB."))
        if issues:
            return DocumentValidation(is_valid=False, detected_type=None, extracted_fields={}, issues=issues)

        # 2. Photos: must be images, no text checks.
        if data.declared_type is DocumentType.PHOTO:
            if not data.mime_type.startswith("image/"):
                issues.append(
                    DocumentIssue(code=IssueCode.TYPE_MISMATCH, message="A photo must be a JPEG or PNG image.")
                )
            detected = DocumentType.PHOTO if data.mime_type.startswith("image/") else detect_type(data.content_text)
            return DocumentValidation(is_valid=not issues, detected_type=detected, extracted_fields={}, issues=issues)

        text = data.content_text.strip()
        if not text:
            issues.append(DocumentIssue(code=IssueCode.UNREADABLE, message="No text could be extracted."))
            return DocumentValidation(is_valid=False, detected_type=None, extracted_fields={}, issues=issues)

        # 3. Type detection + extraction (rules or LLM).
        if self.backend == "rules":
            detected, fields = detect_type(text), extract_fields(text)
        else:
            detected, fields = self._extract_llm(data, meta)

        if detected is not data.declared_type:
            issues.append(
                DocumentIssue(
                    code=IssueCode.TYPE_MISMATCH,
                    message=f"Declared {data.declared_type.value}, looks like {detected.value}.",
                )
            )
            return DocumentValidation(is_valid=False, detected_type=detected, extracted_fields=fields, issues=issues)

        for name in REQUIRED_FIELDS[detected]:
            if name not in fields:
                issues.append(
                    DocumentIssue(code=IssueCode.MISSING_REQUIRED_FIELD, message=f"{name} not found.", field=name)
                )
        issues.extend(self._cross_checks(data, fields))
        return DocumentValidation(is_valid=not issues, detected_type=detected, extracted_fields=fields, issues=issues)

    @staticmethod
    def _cross_checks(data: DocumentValidationInput, fields: dict[str, str]) -> list[DocumentIssue]:
        issues = []
        if (
            data.incident_date
            and (fir_date := parse_date(fields.get("fir_date", "")))
            and fir_date < data.incident_date
        ):
            issues.append(
                DocumentIssue(
                    code=IssueCode.DATE_INCONSISTENT, field="fir_date", message="FIR is dated before the incident."
                )
            )
        valid_till = parse_date(fields.get("valid_till", ""))
        if data.incident_date and valid_till and valid_till < data.incident_date:
            issues.append(
                DocumentIssue(
                    code=IssueCode.LICENCE_EXPIRED,
                    field="valid_till",
                    message="Driving licence had expired on the incident date.",
                )
            )
        reg = fields.get("registration_number")
        if (
            reg
            and data.vehicle_registration
            and (normalise_registration(reg) != normalise_registration(data.vehicle_registration))
        ):
            issues.append(
                DocumentIssue(
                    code=IssueCode.REGISTRATION_MISMATCH,
                    field="registration_number",
                    message="Registration number does not match the insured vehicle.",
                )
            )
        return issues

    def _extract_llm(self, data: DocumentValidationInput, meta: ResponseMetadata) -> tuple[DocumentType, dict]:
        assert self._llm is not None
        user = self.prompt.user_template.format(
            declared_type=data.declared_type.value,
            filename=data.filename,
            document_block=wrap_untrusted("document_text", data.content_text),
        )
        result = self._llm.complete_json(self.prompt.system, user, DocumentExtraction)
        meta.model, meta.input_tokens, meta.output_tokens = result.model, result.input_tokens, result.output_tokens
        meta.cost_usd = cost_usd(result.model, result.input_tokens, result.output_tokens)
        extraction = DocumentExtraction.model_validate(result.data)
        fields = dict(extraction.extracted_fields)
        for name in ungrounded_fields(data.content_text, fields):
            meta.guard_violations.append(f"ungrounded_field:{name}")
            fields.pop(name, None)
        return extraction.detected_type, fields
