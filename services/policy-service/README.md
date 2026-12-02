# policy-service

Quotes, policy purchase, renewal, cancellation and expiry for the Motor Insurance Claims Platform.

| | |
|---|---|
| Status | ✅ Complete (M2) |
| Port | 8002 |
| Specs | [`specs/`](specs/) — api-spec, business-rules, acceptance-criteria, test-scenarios, database-schema |
| Publishes | `policy.purchased`, `policy.renewed`, `policy.cancelled`, `policy.expired` |
| Consumes | `customer.deactivated` (idempotent, queue `policy-service.events`, DLQ after 3 attempts) |
| Called by | claim-service → `GET /internal/policies/{id}` and `POST /internal/policy-wordings/search` (SYSTEM token) |

## Key rules
- **Policy wordings** live in `policy_service/wordings/<TYPE>.md` (versioned, illustrative). They are validated at
  start-up and served to claim-service's coverage check by a BM25 clause search restricted to one policy type
  (POL-BR-21…24). The claim narrative sent in the search is never logged.
- **Claims require ACTIVE** — the internal lookup always returns the *effective* status (read-repair expiry, POL-BR-09).
- **A cancelled policy can never be renewed** (BR-03 → `409 policy_cancelled_cannot_renew`).
- Renewal: ACTIVE within 30 days of `end_date`, EXPIRED within 90 days grace (BR-11).
- One ACTIVE policy per vehicle registration; quotes valid 7 days, single use.
- Premium = third-party tariff + own damage (IDV × rate × age factor) + 18 % GST. Worked example in
  `specs/business-rules.md`.

## Run locally

```bash
pip install -r requirements-dev.txt && pip install -e shared
PYTHONPATH=services/policy-service uvicorn policy_service.main:create_app --factory --port 8002
# customer JWTs from customer-service (same JWT_SECRET) work here
python scripts/issue_service_token.py --subject claim-service   # SYSTEM token for /internal/*
```

## Configuration

| Env var | Default | Rule |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/policy.db` | |
| `JWT_SECRET` / `JWT_ISSUER` / `JWT_AUDIENCE` | must match customer-service | SEC-01 |
| `QUOTE_VALIDITY_DAYS` | 7 | POL-BR-05 |
| `MAX_START_DELAY_DAYS` | 30 | POL-BR-06 |
| `RENEWAL_WINDOW_DAYS` / `RENEWAL_GRACE_DAYS` | 30 / 90 | POL-BR-10/11 |
| `EXPIRY_SWEEP_INTERVAL_SECONDS` | 3600 (0 = off; call the job endpoint from a scheduler) | POL-BR-09 |
| `MESSAGING_BACKEND` / `RABBITMQ_URL` | `memory` | `rabbitmq` starts the consumer + outbox relay |
| `CONSUMER_QUEUE` / `CONSUMER_MAX_ATTEMPTS` | `policy-service.events` / 3 | POL-BR-19 |
| `WORDING_SOURCE` | `local` | `azure_blob` = read wordings from Azure Blob Storage (POL-BR-25) |
| `WORDING_BLOB_CONTAINER` / `WORDING_BLOB_PREFIX` | `policy-wordings` / empty | every `*.md` blob under the prefix is one wording |
| `AZURE_STORAGE_ACCOUNT_URL` | unset | `https://<account>.blob.core.windows.net` + Microsoft Entra ID (`DefaultAzureCredential`; role *Storage Blob Data Reader*) |
| `AZURE_STORAGE_CONNECTION_STRING` | unset | alternative for dev / Azurite |
| `WORDING_REFRESH_SECONDS` | 300 (0 = start-up only) | POL-BR-26: failed refresh keeps the last good set; never loaded → search `503 wording_unavailable` |

### Policy wordings in Azure Blob Storage
```bash
pip install azure-storage-blob azure-identity
export AZURE_STORAGE_ACCOUNT_URL=https://<account>.blob.core.windows.net   # after `az login`
python scripts/upload_wordings.py            # validates, then uploads COMPREHENSIVE.md / THIRD_PARTY.md
WORDING_SOURCE=azure_blob python -m policy_service.main
```
Uploading a new wording version to the container takes effect on the next refresh, no restart.

## Tests

```bash
pytest services/policy-service                     # 68 unit + integration tests
pytest tests/integration tests/api-contract        # cross-service flow + OpenAPI contract
```

## Security notes

| Threat | Mitigation |
|---|---|
| IDOR on policies/quotes | Ownership checked in the application layer; others' ids → 404 |
| Privilege escalation to internal API | `/internal/*` requires `role=SYSTEM` (ADMIN additionally for the expiry job) |
| Lost updates | DB-enforced optimistic locking (`UPDATE … WHERE version=?`) → `409 concurrent_modification` |
| Quote replay / double purchase | Single-use quote + `UNIQUE(policies.quote_id)` |
| Mass assignment (e.g. sending `premium`) | `extra="forbid"`; premium is always computed server-side |
| Poison messages | Bounded retries then DLQ `insurance.events.dlq` |
