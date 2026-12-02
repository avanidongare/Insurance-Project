# Business Context

## Who we are
A digital motor insurer in India selling private-car and two-wheeler policies online and settling claims with a
small adjuster team supported by AI triage.

## Why this platform exists
| Pain today | Target outcome |
|---|---|
| Claims filed by phone/email, re-keyed manually | Self-service submission < 5 min |
| Adjusters read every claim from scratch | AI classification + fraud score on arrival |
| Missing FIR / documents discovered late | Document checklist + AI validation at upload |
| Fraud found after payout | Mandatory review above threshold before approval |
| Customers call to ask "what's my status?" | Live status tracking + event-driven notifications |

## Business rules (authoritative — referenced as BR-*)

| ID | Rule | Enforced in |
|---|---|---|
| **BR-01** | A claim can only be submitted against an **ACTIVE** policy owned by the claimant. | claim-service |
| **BR-02** | Claims with amount **above ₹50,000** (strictly `> 50000.00`) **require an FIR** number at submission and an FIR document before approval. | claim-service, document-service |
| **BR-03** | A policy **cannot be renewed after cancellation**. CANCELLED is terminal. | policy-service |
| **BR-04** | **Fraud review is required** before approval when claim amount `>` `FRAUD_REVIEW_AMOUNT_THRESHOLD` (default ₹1,00,000) **or** fraud risk score `≥` `FRAUD_RISK_SCORE_THRESHOLD` (default 70). Both thresholds are configurable per environment. | fraud-service, claim-service |
| BR-05 | Claim amount must be > 0 and ≤ policy sum insured (IDV). | claim-service |
| BR-06 | Incident date must fall within the policy period and not be in the future. | claim-service |
| BR-07 | A claim must be reported within 30 days of the incident (late reports allowed but flagged for fraud). | claim-service, fraud-service |
| BR-08 | Rejection requires a reason. | claim-service |
| BR-09 | A customer must be ≥ 18 years old to register. | customer-service |
| BR-10 | Email is unique (case-insensitive) and immutable after registration. | customer-service |
| BR-11 | Renewal allowed for ACTIVE policies within 30 days before expiry, or EXPIRED within 90-day grace. | policy-service |
| BR-12 | Deactivated customers cannot log in; their data is retained. | customer-service |
| BR-13 | AI outputs are recommendations; only an ADJUSTER may approve or reject a claim. | all |

## KPIs
- Median submission → first adjuster action < 4 business hours.
- Straight-through triage rate ≥ 70 %.
- Fraud-flag precision ≥ 80 % (measured by eval harness and production review outcomes).
- Customer notification latency < 60 s after state change.

## Out of scope (v1)
Payments/settlement disbursement, garage network, quote underwriting models, multi-language UI.
