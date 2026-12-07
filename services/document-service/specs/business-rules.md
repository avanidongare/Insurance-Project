# document-service — Business Rules

| Spec version | Date | Change |
|---|---|---|
| 1.4 | 2026-12-03 | HTTP security guardrails: headers, body-size and media-type checks, rate limits (DOC-BR-20, SEC-15) |
| 1.3 | 2026-12-03 | Access audit incl. document text sent to the LLM (DOC-BR-19, SEC-12); AI guardrails (AI-GUARD-01) |
| 1.2 | 2026-12-03 | LLM validation through the shared provider factory, incl. Azure OpenAI GPT-4o (DOC-BR-18) |
| 1.1 | 2026-12-03 | Medical documents (injury claims only) and accident reports for the AI decision recommendation (claim-service FR-CLM-08): DOC-BR-08, 16, 17; projection gains `injury_involved` |
| 1.0 | 2026-12-01 | Initial specification (FR-DOC-01…03) |

Platform rules referenced: **BR-02** (FIR evidence), **BR-13**, SEC-04, **SEC-08**, SEC-11, skill.md §7, AR-06, AR-07.

## Concepts
- **Claim projection** — document-service keeps a local, read-only copy of each claim (owner, number, incident date,
  vehicle registration, status) built from `claim.submitted` and `claim.status_changed`. It never calls claim-service.
- **Validation status** — `VALID` / `INVALID`, set by the Document Validation Agent at upload time and optionally
  overridden by an adjuster (manual verification).

## Rules

| ID | Rule | Trace |
|---|---|---|
| DOC-BR-01 | Uploads are allowed for the **claim owner** (CUSTOMER) and for ADJUSTER/ADMIN. Unknown claim, or another customer's claim → `404 claim_not_found`. A claim becomes known when its `claim.submitted` event has been processed (eventual consistency, normally milliseconds; clients retry on 404 immediately after submission). | SEC-04, FR-DOC-01 |
| DOC-BR-02 | No uploads to a **CLOSED** claim → `409 claim_closed`. | — |
| DOC-BR-03 | **Size:** 1 byte … `MAX_UPLOAD_BYTES` (default 10 MB). Empty → `422 empty_file`; larger → `413 file_too_large`. The body is read with a hard cap; oversize uploads are never fully buffered. | §7, SEC-08 |
| DOC-BR-04 | **Type by magic bytes, not by name or client Content-Type:** PDF `%PDF-`, JPEG `FF D8 FF`, PNG `89 50 4E 47 0D 0A 1A 0A`. Anything else → `415 unsupported_media_type`. The stored content type is the detected one. | §7, SEC-08 |
| DOC-BR-05 | **Storage:** server-generated key `<claim_id>/<document_id>.<ext>` under `DOCUMENT_ROOT`; the resolved path must stay inside the root. The original filename is kept **only** as sanitised metadata (basename, control characters removed, ≤ 255 chars). | §7, SEC-08 |
| DOC-BR-06 | A SHA-256 checksum is stored. Same checksum already on **the same claim** → `409 document_already_uploaded`. Same checksum on **another claim** → accepted, `duplicate_document = true` (fraud signal, published in `document.uploaded`). | §7 |
| DOC-BR-07 | At most `MAX_DOCUMENTS_PER_CLAIM` (default 20) documents per claim → `422 document_limit_reached`. | — |
| DOC-BR-08 | `doc_type` ∈ {FIR, DRIVING_LICENCE, REGISTRATION_CERTIFICATE, REPAIR_ESTIMATE, INVOICE, PHOTO, OTHER, **ACCIDENT_REPORT**, **MEDICAL_REPORT**, **HOSPITAL_BILL**, **DISCHARGE_SUMMARY**} (v1.1). The last three are *medical documents*. | domain |
| DOC-BR-09 | **AI validation at upload:** text is extracted (PDF via pypdf; images have no OCR in v1 → empty text) and the Document Validation Agent runs with the claim's incident date and vehicle registration. `validation_status` = VALID/INVALID with `issues[]`, `detected_type`, `extracted_fields`, `validated_by = "ai:<prompt_version>"`. `OTHER` documents are stored without validation (`validation_status = NOT_REQUIRED`). A validator failure stores the document with `validation_status = PENDING` (never blocks the upload). | FR-DOC-03, BR-13 |
| DOC-BR-10 | **Manual verification** (ADJUSTER/ADMIN): `POST /api/v1/documents/{id}/verification {is_valid, note}` sets the status, `validated_by = <adjuster id>`, appends the note, and publishes `document.validated` again. Human decisions override the AI (BR-13). | BR-13 |
| DOC-BR-11 | **Downloads** go through an authorised endpoint only (owner or staff): `Content-Type` = stored detected type, `Content-Disposition: attachment; filename="<document_id>.<ext>"` (never the user-supplied name), `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`. Integrity is re-checked (SHA-256) before serving; mismatch → `500 document_integrity_error` and an ERROR log. | §7, SEC-08 |
| DOC-BR-12 | **Visibility:** customers see type, filename, size, status and issue codes of their documents; `extracted_fields`, `duplicate_document`, `validated_by` and the AI detail are **staff-only** (`staff_view`). | SEC-04, SEC-06 |
| DOC-BR-13 | **Events published** (outbox, same transaction as the metadata row): `document.uploaded {document_id, claim_id, customer_id, doc_type, sha256, duplicate_document}` and `document.validated {document_id, claim_id, doc_type, is_valid, issues[], validated_by}`. `document.validated` is not published while status is PENDING or NOT_REQUIRED. | AR-06 |
| DOC-BR-14 | **Events consumed** (idempotent on `event_id`): `claim.submitted` creates the projection (incl. `injury_involved`, default false, v1.1); `claim.status_changed` updates its status. A status change for an unknown claim raises (retry, then DLQ). | AR-07 |
| DOC-BR-16 | **Medical documents only on injury claims.** MEDICAL_REPORT, HOSPITAL_BILL and DISCHARGE_SUMMARY can be uploaded only when the claim's `claim.submitted` had `injury_involved = true` (stored on the projection; default false) → else `422 medical_documents_not_applicable`. Health data is collected only where it is needed. Their extracted fields stay in document-service and are staff-only (DOC-BR-12); `document.validated` carries only type, validity and issue codes, as for every document. | claim-service CLM-BR-29/30, SEC-06, data minimisation |
| DOC-BR-17 | **Validation of the new types** (Document Validation Agent, same pipeline as DOC-BR-09). Required fields: ACCIDENT_REPORT `report_number`, `accident_date`; MEDICAL_REPORT `hospital_name`, `report_date`; HOSPITAL_BILL `bill_number`, `total_amount`; DISCHARGE_SUMMARY `hospital_name`, `admission_date`, `discharge_date`. Cross-checks → `DATE_INCONSISTENT`: accident date ≠ claim incident date; medical report dated, or admission, before the incident; discharge before admission. An accident report's registration number must match the insured vehicle (`REGISTRATION_MISMATCH`, as for the RC). Diagnoses and other clinical details are **not** extracted. | FR-CLM-08, BR-13 |
| DOC-BR-19 | **Access audit** per SEC-12 (`access_audit_log`, `GET /api/v1/access-log` for ADMIN) — downloads included (`read` of `document`). Each time a document's text is sent to an external LLM, a row `action = ai_input`, `actor_id = ai:document-validation`, `resource_type = document` and the document id is recorded with provider and model, also when the call fails or is blocked by AI-GUARD-01. | SEC-12, SEC-13 |
| DOC-BR-18 | **LLM provider & fallback.** `AI_BACKEND=llm` (`claude` = `llm`) runs the Document Validation Agent's field extraction on the provider of skill.md AI-PROV-01 (e.g. GPT-4o in Microsoft Foundry); deterministic checks (size, type, required fields, date cross-checks) still apply to its output. If the LLM call fails, the rules backend validates the document instead, so it is not left PENDING; `validated_by` stays `ai:<prompt_version>` and the fallback is logged. | AR-11, NFR-02 |
| DOC-BR-15 | **Consistency:** the file is written before the DB commit; if the commit fails the file is deleted (compensation). Orphans from a crash between the two steps are tolerated (cleanup job: roadmap). | — |
| DOC-BR-20 | **HTTP security guardrails** per SEC-15. Routes: `ai`: `POST /api/v1/claims/{id}/documents`; `MAX_REQUEST_BYTES` 11 MiB and `multipart/form-data` allowed on that route. Over a limit → `429 rate_limited` with `Retry-After`; oversized body → `413 payload_too_large`; wrong media type → `415 unsupported_media_type`. | SEC-15 |

## Open questions
- OCR for images (roadmap: Claude vision backend for `AI_BACKEND=claude`).
- Malware scanning (ClamAV sidecar) before files are made downloadable.
- Retention / deletion policy for documents of closed claims.
