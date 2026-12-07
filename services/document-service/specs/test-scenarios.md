# document-service — Test Scenarios

Legend: **U** unit, **I** integration (`services/document-service/tests/integration`, temp DOCUMENT_ROOT),
**X** cross-service (`tests/integration`), **C** contract.

| # | Scenario | Type | AC / Rule | Test |
|---|---|---|---|---|
| 1 | Magic-byte sniffing (PDF/JPEG/PNG; GIF, EXE, text, short input) | U | AC-DOC-04 | `test_domain.py::test_sniff_content_type` |
| 2 | Filename sanitisation (traversal, control chars, length, empty) | U | AC-DOC-06 | `test_domain.py::test_sanitize_filename` |
| 3 | Local storage: path confinement, round trip, delete, rejects bad keys | U | DOC-BR-05 | `test_storage.py` |
| 4 | PDF text extraction; corrupt PDF → empty text | U | DOC-BR-09 | `test_storage.py::test_pdf_text_extraction` |
| 5 | Upload VALID FIR + events + file location | I | AC-DOC-01 | `test_api_upload.py::test_upload_valid_fir` |
| 6 | INVALID FIR variants | I | AC-DOC-02 | `test_upload_invalid_fir` |
| 7 | RC registration cross-check | I | AC-DOC-03 | `test_rc_registration_cross_check` |
| 8 | Content sniffing over the API | I | AC-DOC-04 | `test_content_type_by_magic_bytes` |
| 9 | Size limits incl. boundary | I | AC-DOC-05 | `test_size_limits` |
| 10 | Filename traversal | I | AC-DOC-06 | `test_filename_is_never_a_path` |
| 11 | Duplicate same/other claim | I | AC-DOC-07 | `test_duplicates` |
| 12 | Per-claim document limit | I | AC-DOC-08 | `test_document_limit` |
| 13 | Access control | I | AC-DOC-09 | `test_api_access.py` |
| 14 | Closed claim | I | AC-DOC-10 | `test_closed_claim_blocks_upload` |
| 15 | Download headers + integrity | I | AC-DOC-11 | `test_api_access.py::test_download_headers_and_integrity` |
| 16 | Unreadable image + manual verification | I | AC-DOC-12 | `test_api_verification.py` |
| 17 | PHOTO / OTHER / validator failure | I | AC-DOC-13 | `test_api_verification.py::test_status_variants` |
| 18 | Consumer idempotency | I | AC-DOC-14 | `test_api_events.py` |
| 19 | Commit failure removes the file | I | AC-DOC-15 | `test_api_events.py::test_commit_failure_removes_file` |
| 20 | FIR upload unblocks claim approval | X | AC-DOC-16 | `tests/integration/test_claim_end_to_end.py` |
| 21 | OpenAPI ⇔ api-spec; problem+json | C | AR-09/10 | `tests/api-contract/test_document_contract.py` |
| 22 | Medical documents rejected on non-injury claims, accepted on injury claims | I | AC-DOC-17 | `test_api_medical.py` |
| 23 | Accident report / medical document validation (dataset DV-016…) | AI eval | AC-DOC-18, 19 | `tests/ai-evals/test_ai_eval_gates.py` (document_validation) |
| 24 | LLM failure → rules validation | U | AC-DOC-20 | `tests/unit/test_validator_fallback.py` |
| 25 | Upload/download audited; ai_input row only with an LLM backend; ADMIN-only access log | I | AC-DOC-21 | `test_api_access_audit.py` |
