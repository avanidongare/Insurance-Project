# document-service — API Specification

| Spec version | Date | Change |
|---|---|---|
| 1.2 | 2026-12-03 | §7 access log (DOC-BR-19) |
| 1.1 | 2026-12-03 | New `doc_type`s ACCIDENT_REPORT, MEDICAL_REPORT, HOSPITAL_BILL, DISCHARGE_SUMMARY; `422 medical_documents_not_applicable` (DOC-BR-16) |
| 1.0 | 2026-12-01 | Initial |

Base URL (local): `http://localhost:8004`. Conventions and RFC 7807 errors: `skill.md` §5. JWTs from customer-service.

## Schemas

**DocumentResponse**

| Field | Type | Notes |
|---|---|---|
| `id`, `claim_id` | string | |
| `doc_type` | enum (DOC-BR-08) | as declared |
| `original_filename` | string | sanitised |
| `content_type` | `application/pdf` \| `image/jpeg` \| `image/png` | detected |
| `size_bytes` | int | |
| `sha256` | string | hex |
| `validation_status` | `VALID` \| `INVALID` \| `PENDING` \| `NOT_REQUIRED` | |
| `issue_codes` | string[] | |
| `uploaded_at`, `updated_at` | datetime | |
| `staff_view` | object \| null | **null for customers**: `detected_type, extracted_fields, issues[{code, message, field}], duplicate_document, validated_by, validated_at, uploaded_by, notes[]` |

---

## 1. Upload — `POST /api/v1/claims/{claim_id}/documents` (owner CUSTOMER, ADJUSTER, ADMIN)

`multipart/form-data`: `file` (binary, required), `doc_type` (required).

| Status | Body / `type` |
|---|---|
| 201 | DocumentResponse, `Location: /api/v1/documents/{id}` |
| 404 | `claim_not_found` |
| 409 | `claim_closed` / `document_already_uploaded` |
| 413 | `file_too_large` |
| 415 | `unsupported_media_type` |
| 422 | `empty_file` / `document_limit_reached` / `medical_documents_not_applicable` (DOC-BR-16) / `validation_error` |

Side effects: `document.uploaded`; `document.validated` when status is VALID/INVALID.

## 2. List claim documents — `GET /api/v1/claims/{claim_id}/documents` (owner, ADJUSTER, ADMIN)
`200 DocumentResponse[]` (oldest first) · `404 claim_not_found`.

## 3. Get document metadata — `GET /api/v1/documents/{document_id}` (owner, ADJUSTER, ADMIN)
`200 DocumentResponse` · `404 document_not_found`.

## 4. Download — `GET /api/v1/documents/{document_id}/content` (owner, ADJUSTER, ADMIN)
`200` binary with headers per DOC-BR-11 · `404 document_not_found` · `500 document_integrity_error`.

## 5. Manual verification — `POST /api/v1/documents/{document_id}/verification` (ADJUSTER, ADMIN)

Request `{ "is_valid": bool, "note": string 5–500 }`

| Status | Body / `type` |
|---|---|
| 200 | DocumentResponse |
| 403 | `forbidden` |
| 404 | `document_not_found` |
| 422 | `validation_error` |

Side effect: `document.validated` with `validated_by = <adjuster id>`.

## 7. Access log — `GET /api/v1/access-log` (ADMIN)
SEC-12 audit trail of this service, newest first. Query: `actor_id`, `resource_id`, `action`
(`read`|`create`|`update`|`delete`|`ai_input`), `since` (datetime), `limit` (1–200, default 50), `offset`.

| Status | Body / `type` |
|---|---|
| 200 | `{items: [{id, occurred_at, actor_id, actor_role, action, method, route, resource_type, resource_id, status_code, outcome, detail, correlation_id}], total, limit, offset}` |
| 401 | `not_authenticated` / `invalid_token` |
| 403 | `forbidden` (non-ADMIN) |
| 422 | `validation_error` |

## 6. Probes 🔓
`GET /health` → `200 {"status": "ok", "service": "document-service"}` · `GET /ready` → 200 / 503 (DB and document root writable).

## Consumed events (queue `document-service.events`)
| Event | Required `data` |
|---|---|
| `claim.submitted` | `claim_id, claim_number, customer_id, incident_date, vehicle_registration` |
| `claim.status_changed` | `claim_id, to_status` |

## Security guardrails (SEC-15)

Every endpoint can also answer `413 payload_too_large`, `415 unsupported_media_type` or `429 rate_limited` (with `Retry-After`), as problem+json, before the endpoint runs. Rate-limited routes: `ai`: `POST /api/v1/claims/{id}/documents`; `MAX_REQUEST_BYTES` 11 MiB and `multipart/form-data` allowed on that route. Responses carry the SEC-15 security headers.
