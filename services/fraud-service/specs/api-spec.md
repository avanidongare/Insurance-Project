# fraud-service — API Specification

| Spec version | Date | Change |
|---|---|---|
| 1.1 | 2026-12-03 | §5 access log (FRD-BR-14) |
| 1.0 | 2026-12-01 | Initial |

Base URL (local): `http://localhost:8005`. Conventions and RFC 7807 errors: `skill.md` §5. **All endpoints except
probes require ADJUSTER or ADMIN** (customers → `403 forbidden`).

## Schemas

**AssessmentResponse**

| Field | Type |
|---|---|
| `claim_id`, `claim_number`, `customer_id` | string |
| `assessment_version` | int |
| `risk_score` | int 0–100 |
| `risk_level` | `LOW` \| `MEDIUM` \| `HIGH` |
| `flags` | `[{code, weight, reason}]` |
| `requires_manual_review` | bool |
| `rationale` | string |
| `backend` | `rules` \| `claude` \| `rules-fallback` |
| `prompt_version` | string |
| `review_status` | `NOT_REQUIRED` \| `PENDING` \| `COMPLETED` |
| `review` | `{outcome, reviewer_id, notes, reviewed_at, assessment_version}` \| null |
| `versions` | `[{assessment_version, trigger, risk_score, risk_level, flags[], requires_manual_review, backend, assessed_at}]` oldest first |
| `assessed_at`, `updated_at` | datetime |

---

## 1. Review queue — `GET /api/v1/fraud/assessments?review_status=&risk_level=&requires_manual_review=&limit=20&offset=0`
`200 {items: AssessmentResponse[], total, limit, offset}` ordered by `risk_score` desc · `403` · `422`.

## 2. Get assessment — `GET /api/v1/fraud/assessments/{claim_id}`
`200 AssessmentResponse` · `403 forbidden` · `404 assessment_not_found`.

## 3. Record review — `POST /api/v1/fraud/assessments/{claim_id}/review`

Request `{ "outcome": "CLEARED" | "CONFIRMED_FRAUD", "notes": string 5–1000 }`

| Status | Body / `type` |
|---|---|
| 200 | AssessmentResponse (`review_status: COMPLETED`) |
| 403 | `forbidden` |
| 404 | `assessment_not_found` |
| 409 | `review_already_completed` / `concurrent_modification` |
| 422 | `validation_error` |

Side effect: `fraud.review_completed {claim_id, outcome, reviewer_id, assessment_version}`.

## 5. Access log — `GET /api/v1/access-log` (ADMIN)
SEC-12 audit trail of this service, newest first. Query: `actor_id`, `resource_id`, `action`
(`read`|`create`|`update`|`delete`|`ai_input`), `since` (datetime), `limit` (1–200, default 50), `offset`.

| Status | Body / `type` |
|---|---|
| 200 | `{items: [{id, occurred_at, actor_id, actor_role, action, method, route, resource_type, resource_id, status_code, outcome, detail, correlation_id}], total, limit, offset}` |
| 401 | `not_authenticated` / `invalid_token` |
| 403 | `forbidden` (non-ADMIN) |
| 422 | `validation_error` |

## 4. Probes 🔓
`GET /health` → `200 {"status": "ok", "service": "fraud-service"}` · `GET /ready` → 200 / 503.

## Consumed events (queue `fraud-service.events`)
| Event | Effect |
|---|---|
| `claim.submitted` | Assess (FRD-BR-01/02) → `fraud.assessed` v1 |
| `document.uploaded` | If `duplicate_document`: re-assess (FRD-BR-05) → `fraud.assessed` vN |

## Published events
| Event | `data` |
|---|---|
| `fraud.assessed` | `claim_id, assessment_version, risk_score, risk_level, flags[], requires_manual_review` |
| `fraud.review_completed` | `claim_id, outcome, reviewer_id, assessment_version` |

## Security guardrails (SEC-15)

Every endpoint can also answer `413 payload_too_large`, `415 unsupported_media_type` or `429 rate_limited` (with `Retry-After`), as problem+json, before the endpoint runs. Rate-limited routes: no `auth` or `ai` routes (default limit only). Responses carry the SEC-15 security headers.
