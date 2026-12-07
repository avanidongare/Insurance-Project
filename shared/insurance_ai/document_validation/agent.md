# Document Validation Agent

| | |
|---|---|
| Owner | fraud-ai-engineer |
| Consumer | document-service (on upload) → publishes `document.validated` |
| Requirement | FR-DOC-03, BR-02 (FIR evidence), skill.md §7 & §12 |
| Backends | `rules` (default) · `claude` (opt-in, text extraction assistance) |
| Prompt | [`prompt.md`](prompt.md) |
| Dataset | [`evaluation-dataset.json`](evaluation-dataset.json) |

## Purpose
Check an uploaded claim document: allowed file type and size, **detect** its real type, **extract** mandatory
fields, and cross-check them against the claim (incident date, vehicle registration).

## Input — `DocumentValidationInput`
`declared_type, filename, mime_type (sniffed from magic bytes by document-service), size_bytes,
content_text (extracted text / OCR — untrusted), incident_date, vehicle_registration`

## Output — `DocumentValidation`
| Field | Notes |
|---|---|
| `is_valid` | `true` iff `issues` is empty |
| `detected_type` | `FIR`, `DRIVING_LICENCE`, `REGISTRATION_CERTIFICATE`, `REPAIR_ESTIMATE`, `INVOICE`, `ACCIDENT_REPORT`, `MEDICAL_REPORT`, `HOSPITAL_BILL`, `DISCHARGE_SUMMARY`, `PHOTO`, `OTHER`, or `null` when unreadable |
| `extracted_fields` | e.g. `fir_number`, `police_station`, `fir_date`, `dl_number`, `valid_till`, `registration_number`, `total_amount` |
| `issues[]` | `{code, message, field}` |

## Issue codes
| Code | Condition |
|---|---|
| `UNSUPPORTED_FILE_TYPE` | MIME not in {application/pdf, image/jpeg, image/png} |
| `FILE_TOO_LARGE` | > 10 MB |
| `UNREADABLE` | non-photo document with no extractable text |
| `TYPE_MISMATCH` | detected type ≠ declared type (PHOTO must be an image) |
| `MISSING_REQUIRED_FIELD` | mandatory field for the type not found (one issue per field) |
| `DATE_INCONSISTENT` | FIR / medical report / admission dated before the incident; accident report date ≠ incident date; discharge before admission |
| `LICENCE_EXPIRED` | DL `valid_till` before the incident date |
| `REGISTRATION_MISMATCH` | RC or accident-report registration ≠ insured vehicle registration (normalised) |

Mandatory fields: FIR → `fir_number, police_station, fir_date`; DL → `dl_number, valid_till`;
RC → `registration_number`; REPAIR_ESTIMATE → `total_amount`; INVOICE → `invoice_number, total_amount`;
ACCIDENT_REPORT → `report_number, accident_date`; MEDICAL_REPORT → `hospital_name, report_date`;
HOSPITAL_BILL → `bill_number, total_amount`; DISCHARGE_SUMMARY → `hospital_name, admission_date, discharge_date`
(DOC-BR-17). Medical documents are accepted only on injury claims (DOC-BR-16); clinical details such as diagnoses
are never extracted.

## Guardrails
- **Hallucination check:** every extracted field value must appear verbatim (case-insensitive) in `content_text`;
  otherwise it is discarded and recorded in `guard_violations`. Cross-checks always run in code.
- File-type and size checks are deterministic and run before any model call.
- LLM output (`DocumentExtraction`, prompt v1.2.0) returns `extracted_fields` as a list of `{name, value}` with `name`
  from a closed set, so strict-schema providers (Azure OpenAI) accept it. An Azure content-filter block (e.g. the
  DV-015 injection) is a refusal; document-service then validates with rules (DOC-BR-18).
- Document text is untrusted (dataset case DV-015 contains an injection attempt).

## Metrics & gates
Validity accuracy ≥ 0.90, precision on "invalid" ≥ 0.90, detected-type accuracy ≥ 0.90, issue-code exact match
reported, p95 < 50 ms (rules), hallucinations = 0, no regressions.
