# document-service — Business Rules

| Spec version | Date | Change |
|---|---|---|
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
| DOC-BR-08 | `doc_type` ∈ {FIR, DRIVING_LICENCE, REGISTRATION_CERTIFICATE, REPAIR_ESTIMATE, INVOICE, PHOTO, OTHER}. | domain |
| DOC-BR-09 | **AI validation at upload:** text is extracted (PDF via pypdf; images have no OCR in v1 → empty text) and the Document Validation Agent runs with the claim's incident date and vehicle registration. `validation_status` = VALID/INVALID with `issues[]`, `detected_type`, `extracted_fields`, `validated_by = "ai:<prompt_version>"`. `OTHER` documents are stored without validation (`validation_status = NOT_REQUIRED`). A validator failure stores the document with `validation_status = PENDING` (never blocks the upload). | FR-DOC-03, BR-13 |
| DOC-BR-10 | **Manual verification** (ADJUSTER/ADMIN): `POST /api/v1/documents/{id}/verification {is_valid, note}` sets the status, `validated_by = <adjuster id>`, appends the note, and publishes `document.validated` again. Human decisions override the AI (BR-13). | BR-13 |
| DOC-BR-11 | **Downloads** go through an authorised endpoint only (owner or staff): `Content-Type` = stored detected type, `Content-Disposition: attachment; filename="<document_id>.<ext>"` (never the user-supplied name), `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`. Integrity is re-checked (SHA-256) before serving; mismatch → `500 document_integrity_error` and an ERROR log. | §7, SEC-08 |
| DOC-BR-12 | **Visibility:** customers see type, filename, size, status and issue codes of their documents; `extracted_fields`, `duplicate_document`, `validated_by` and the AI detail are **staff-only** (`staff_view`). | SEC-04, SEC-06 |
| DOC-BR-13 | **Events published** (outbox, same transaction as the metadata row): `document.uploaded {document_id, claim_id, customer_id, doc_type, sha256, duplicate_document}` and `document.validated {document_id, claim_id, doc_type, is_valid, issues[], validated_by}`. `document.validated` is not published while status is PENDING or NOT_REQUIRED. | AR-06 |
| DOC-BR-14 | **Events consumed** (idempotent on `event_id`): `claim.submitted` creates the projection; `claim.status_changed` updates its status. A status change for an unknown claim raises (retry, then DLQ). | AR-07 |
| DOC-BR-15 | **Consistency:** the file is written before the DB commit; if the commit fails the file is deleted (compensation). Orphans from a crash between the two steps are tolerated (cleanup job: roadmap). | — |

## Open questions
- OCR for images (roadmap: Claude vision backend for `AI_BACKEND=claude`).
- Malware scanning (ClamAV sidecar) before files are made downloadable.
- Retention / deletion policy for documents of closed claims.
