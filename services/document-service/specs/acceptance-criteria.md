# document-service — Acceptance Criteria

| ID | Scenario | Rules |
|---|---|---|
| AC-DOC-01 | **Given** a known claim owned by the customer **When** uploading a readable FIR PDF dated on/after the incident **Then** 201, `content_type=application/pdf`, `validation_status=VALID`, file stored at `<root>/<claim_id>/<document_id>.pdf`, `document.uploaded` and `document.validated {is_valid: true, doc_type: FIR}` published, `staff_view` null for the customer. | FR-DOC-01/03, DOC-BR-05, 09, 13 |
| AC-DOC-02 | **Given** an FIR PDF missing the FIR number, or dated before the incident **Then** 201 with `INVALID` and issue codes `MISSING_REQUIRED_FIELD` / `DATE_INCONSISTENT`; `document.validated {is_valid: false}`. | BR-02, DOC-BR-09 |
| AC-DOC-03 | **Given** an RC PDF whose registration differs from the claim's vehicle **Then** `INVALID` with `REGISTRATION_MISMATCH`; matching (with spaces/hyphens) → `VALID`. | DOC-BR-09 |
| AC-DOC-04 | **Given** a file whose bytes are not PDF/JPEG/PNG (e.g. a renamed `.exe` sent as `application/pdf`, a GIF) **Then** 415 `unsupported_media_type`; a PNG named `photo.pdf` is stored as `image/png`. | DOC-BR-04 |
| AC-DOC-05 | **Given** an empty file **Then** 422 `empty_file`; `MAX_UPLOAD_BYTES + 1` → 413 `file_too_large`; exactly the limit → 201. | DOC-BR-03 |
| AC-DOC-06 | **Given** a filename like `../../etc/passwd` or with control characters **Then** stored path is still `<root>/<claim_id>/<id>.<ext>` and `original_filename` is sanitised. | DOC-BR-05 |
| AC-DOC-07 | **Given** the same bytes uploaded twice to one claim **Then** second → 409 `document_already_uploaded`; uploaded to another claim → 201 with `staff_view.duplicate_document = true` and `document.uploaded.duplicate_document = true`. | DOC-BR-06 |
| AC-DOC-08 | **Given** a claim with 20 documents **Then** the 21st → 422 `document_limit_reached`. | DOC-BR-07 |
| AC-DOC-09 | **Given** another customer's claim or an unknown claim **Then** upload/list → 404 `claim_not_found`; another customer's document metadata/content → 404 `document_not_found`; ADJUSTER can upload, list and download any. | DOC-BR-01, 11 |
| AC-DOC-10 | **Given** a CLOSED claim (via `claim.status_changed`) **Then** upload → 409 `claim_closed`; listing/downloading still works. | DOC-BR-02 |
| AC-DOC-11 | **Given** a stored document **When** downloading **Then** bytes identical, headers per DOC-BR-11; if the file on disk was tampered with → 500 `document_integrity_error`. | DOC-BR-11 |
| AC-DOC-12 | **Given** a JPEG declared as DRIVING_LICENCE (no OCR) **Then** `INVALID` with `UNREADABLE`; adjuster verification `{is_valid: true}` → `VALID`, `validated_by = adjuster id`, `document.validated {is_valid: true}`; CUSTOMER → 403; note < 5 chars → 422. | DOC-BR-09, 10, BR-13 |
| AC-DOC-13 | **Given** a PHOTO (JPEG) **Then** `VALID`; an `OTHER` document → `NOT_REQUIRED` and no `document.validated`; the validator raising → `PENDING`, upload still 201, no `document.validated`. | DOC-BR-09, 13 |
| AC-DOC-14 | **Given** `claim.submitted` / `claim.status_changed` delivered twice **Then** applied once; a status change for an unknown claim raises. | DOC-BR-14 |
| AC-DOC-15 | **Given** a DB failure at commit **Then** the stored file is removed (no orphan). | DOC-BR-15 |
| AC-DOC-16 | **End-to-end:** an FIR uploaded through document-service unblocks approval of a > ₹50,000 claim in claim-service (via `document.validated`). | BR-02 |
