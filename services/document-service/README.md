# document-service

Claim document upload, local file storage, AI validation and secure download.

| | |
|---|---|
| Status | ✅ Complete (M4) |
| Port | 8004 |
| Specs | [`specs/`](specs/) — api-spec, business-rules, acceptance-criteria, test-scenarios, database-schema |
| Publishes | `document.uploaded` (incl. `duplicate_document` fraud signal), `document.validated` |
| Consumes | `claim.submitted` (claim projection), `claim.status_changed` |
| AI | Document Validation Agent (`AI_BACKEND=rules|claude|off`); adjusters can override (BR-13) |

## Upload pipeline

```
auth + claim ownership (local projection) ─▶ claim not CLOSED ─▶ size (empty / > 10 MB, early Content-Length check)
 ─▶ type by magic bytes (PDF/JPEG/PNG) ─▶ SHA-256 (same claim → 409, other claim → duplicate flag)
 ─▶ per-claim limit ─▶ text extraction (pypdf) + Document Validation Agent ─▶ atomic file write
 ─▶ DB row + outbox events in one transaction (file deleted if the commit fails)
```

| Status | Meaning |
|---|---|
| `VALID` / `INVALID` | Agent (or adjuster) decision; `document.validated` published |
| `PENDING` | Validator unavailable — upload still accepted |
| `NOT_REQUIRED` | `OTHER` documents |

JPEG/PNG documents are extracted with Tesseract OCR. OCR or extraction failure leaves the document `INVALID / UNREADABLE`; an adjuster resolves it via
`POST /api/v1/documents/{id}/verification`.

## Run locally

```bash
pip install -r requirements-dev.txt && pip install -e shared
PYTHONPATH=services/document-service DOCUMENT_ROOT=./data/documents \
  uvicorn document_service.main:create_app --factory --port 8004
```

## Configuration

| Env var | Default | Rule |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/document.db` | |
| `DOCUMENT_ROOT` | `./data/documents` | DOC-BR-05 |
| `MAX_UPLOAD_BYTES` | 10485760 | DOC-BR-03 |
| `MAX_DOCUMENTS_PER_CLAIM` | 20 | DOC-BR-07 |
| `AI_BACKEND` | `rules` | DOC-BR-09 |
| `MESSAGING_BACKEND` / `RABBITMQ_URL` | `memory` | `rabbitmq` starts consumer + outbox relay |
| `RATE_LIMIT_PER_MINUTE` / `AUTH_RATE_LIMIT_PER_MINUTE` / `AI_RATE_LIMIT_PER_MINUTE` / `MAX_REQUEST_BYTES` / `RATE_LIMIT_ENABLED` | 300 / 20 / 20 / 1 MiB / true | HTTP security guardrails (SEC-15) |

## Tests

```bash
pytest services/document-service                    # 44 unit + integration
pytest tests/integration/test_claim_end_to_end.py   # FIR upload unblocks claim approval (4 services)
```

## Security notes (SEC-08)

| Threat | Mitigation |
|---|---|
| Malicious file types (HTML/SVG/EXE disguised as PDF) | Magic-byte allow-list; client name/Content-Type ignored |
| Path traversal | Server-generated keys, regex re-validated, resolved path confined to root |
| Stored XSS via download | `attachment` disposition with server-generated name, `nosniff`, `CSP: sandbox` |
| Header injection via filename | User filename never used in headers |
| Tampered files at rest | SHA-256 re-checked on every download → 500 + ERROR log |
| Resource exhaustion | Content-Length pre-check, capped read, per-claim document limit |
| IDOR | Ownership from the claim projection; others' claims/documents → 404 |
| Fraud via reused evidence | Same file on another claim flagged `duplicate_document` and published |

Roadmap: malware scanning (ClamAV) before download, OCR for images, retention policy.
