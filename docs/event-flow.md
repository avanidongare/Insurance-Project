# Event Flow

Broker: RabbitMQ, exchange **`insurance.events`** (type `topic`, durable). Routing key = `event_type`.
Each consumer owns a durable queue `<service>.events` bound to the keys it needs, with a DLQ
`insurance.events.dlq` after 3 failed deliveries.

## Envelope (v1)

```json
{
  "event_id": "7d0c…",            // UUIDv4, idempotency key
  "event_type": "claim.submitted",
  "event_version": 1,
  "occurred_at": "2026-12-01T10:00:00+00:00",
  "source": "claim-service",
  "correlation_id": "c0ffee…",    // propagated from the HTTP request
  "data": { }
}
```

## Event catalogue

| Event | Producer | Payload (`data`) | Consumers |
|---|---|---|---|
| `customer.registered` | customer | `customer_id, full_name, email` | notification |
| `customer.updated` | customer | `customer_id, changed_fields[]` | notification |
| `customer.deactivated` | customer | `customer_id` | policy, notification |
| `customer.kyc_verified` | customer | `customer_id` (no PAN / Aadhaar, SEC-14) | — (informational; policy and claim check KYC synchronously, POL-BR-27 / CLM-BR-37) |
| `policy.purchased` | policy | `policy_id, customer_id, policy_number, start_date, end_date, sum_insured` | notification |
| `policy.renewed` | policy | `policy_id, customer_id, new_end_date` | notification |
| `policy.cancelled` | policy | `policy_id, customer_id, reason` | claim, notification |
| `policy.expired` | policy | `policy_id, customer_id` | notification |
| `claim.submitted` | claim | `claim_id, claim_number, customer_id, policy_id, policy_number, policy_type, vehicle_registration, amount, sum_insured, policy_start_date, incident_date, incident_time, reported_date, fir_number, has_witness, injury_involved, prior_claims_12m, description, category, severity` | fraud, document, notification |
| `claim.status_changed` | claim | `claim_id, claim_number, customer_id, from_status, to_status, reason, actor_id` | document, notification |
| `document.uploaded` | document | `document_id, claim_id, customer_id, doc_type, sha256, duplicate_document` | fraud (re-assessment on duplicates) |
| `document.validated` | document | `document_id, claim_id, doc_type, is_valid, issues[], validated_by` | claim (FIR guard + document facts for the decision recommendation) |
| `fraud.assessed` | fraud | `claim_id, assessment_version, risk_score, risk_level, flags[], requires_manual_review` | claim |
| `fraud.review_completed` | fraud | `claim_id, outcome, reviewer_id, assessment_version` | claim, notification |

## Flow 1 — Registration

```mermaid
sequenceDiagram
    participant C as Customer
    participant CUS as customer-service
    participant DB as customer.db
    participant MQ as RabbitMQ
    participant N as notification-service
    C->>CUS: POST /api/v1/customers
    CUS->>DB: INSERT customer + INSERT outbox_events (same tx)
    CUS-->>C: 201 Created
    CUS->>MQ: relay publishes customer.registered
    MQ->>N: customer.registered
    N->>N: send welcome email (log adapter)
```

## Flow 2 — Claim submission & fraud triage

```mermaid
sequenceDiagram
    participant C as Customer
    participant CLM as claim-service
    participant POL as policy-service
    participant MQ as RabbitMQ
    participant F as fraud-service
    participant D as document-service
    participant N as notification-service
    C->>CLM: POST /api/v1/claims
    CLM->>POL: GET /internal/policies/{id}
    POL-->>CLM: status=ACTIVE, owner, sum_insured
    CLM->>CLM: rules: active policy, amount ≤ IDV, FIR if > ₹50,000, classify (AI)
    CLM-->>C: 201 SUBMITTED
    CLM->>MQ: claim.submitted
    MQ->>F: claim.submitted
    F->>F: Fraud Detection Agent → score, flags
    F->>MQ: fraud.assessed
    MQ->>CLM: fraud.assessed (set fraud_review_required)
    MQ->>D: claim.submitted (open document checklist)
    MQ->>N: claim.submitted (acknowledgement)
```

## Flow 3 — Adjudication

```mermaid
stateDiagram-v2
    [*] --> SUBMITTED
    SUBMITTED --> IN_REVIEW: adjuster picks up
    IN_REVIEW --> APPROVED: FIR ok (if > ₹50k) AND fraud review done (if required)
    IN_REVIEW --> REJECTED: reason mandatory
    APPROVED --> CLOSED: settlement paid
    REJECTED --> CLOSED
    CLOSED --> [*]
```

Each transition emits `claim.status_changed` → notification-service informs the customer.

## Reliability rules

1. **Outbox:** events are written in the same DB transaction as the state change; the relay publishes and marks
   `published_at`. Relay failure ⇒ retried, never lost.
2. **Idempotency:** consumers record `event_id` in `processed_events`; duplicates are acknowledged and skipped.
3. **Ordering:** not guaranteed across aggregates; consumers must tolerate out-of-order events (use `occurred_at`
   and state-machine guards).
4. **Versioning:** additive payload changes keep `event_version`; breaking changes publish `vN+1` in parallel.
