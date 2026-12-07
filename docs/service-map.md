# Service Map

| Service | Port | Python package | DB file | Status |
|---|---|---|---|---|
| customer-service | 8001 | `customer_service` | `data/customer.db` | ✅ Implemented |
| policy-service | 8002 | `policy_service` | `data/policy.db` | ✅ Implemented (incl. policy assistant RAG chatbot, FR-POL-07) |
| claim-service | 8003 | `claim_service` | `data/claim.db` | ✅ Implemented |
| document-service | 8004 | `document_service` | `data/document.db` + `data/documents/` | ✅ Implemented |
| fraud-service | 8005 | `fraud_service` | `data/fraud.db` | ✅ Implemented |
| notification-service | 8006 | `notification_service` | `data/notification.db` | ✅ Implemented |

## Dependency matrix

Rows call / depend on columns. `S` = synchronous REST, `A` = asynchronous event.

| ↓ depends on → | customer | policy | claim | document | fraud | notification |
|---|---|---|---|---|---|---|
| customer | — | | | | | |
| policy | A (`customer.deactivated`) | — | | | | |
| claim | S (`/internal/customers/{id}`, decision recommendation) | S (`/internal/policies/{id}`, `/internal/policy-wordings/search`), A (`policy.cancelled`) | — | A (`document.validated`) | A (`fraud.assessed`) | |
| document | | | A (`claim.submitted`, `claim.status_changed`) | — | | |
| fraud | | | A (`claim.submitted`) | A (`document.uploaded`) | — | |
| notification | A | A | A | | A | — |

All services trust JWTs issued by customer-service (shared verification config: `JWT_SECRET`, `JWT_ISSUER`, `JWT_AUDIENCE`).

## Data ownership

| Data | Owner | Others hold |
|---|---|---|
| Customer profile, credentials | customer | `customer_id` reference only |
| Policy, vehicle, sum insured (IDV) | policy | claim holds `policy_id` + snapshot of IDV at submission |
| Claim, status history | claim | fraud/document/notification hold `claim_id` |
| Document binary + metadata (incl. medical details) | document | claim holds validation outcomes per document — type, valid, issue codes (from events) |
| Fraud assessment | fraud | claim holds `fraud_risk_score`, `fraud_review_required` (from events) |
| Notifications | notification | — |

## AI component placement

| Agent | Package | Invoked by (target) |
|---|---|---|
| Claim Classification | `insurance_ai.claim_classification` | claim-service on submission |
| Fraud Detection | `insurance_ai.fraud_detection` | fraud-service on `claim.submitted` |
| Document Validation | `insurance_ai.document_validation` | document-service on upload |
| Claim Decision | `insurance_ai.claim_decision` | claim-service on `POST /api/v1/claims/{id}/decision-recommendation` (staff) |
