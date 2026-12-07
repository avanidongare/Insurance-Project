# Insurance Domain Model

## Aggregates
- **Customer** — identity + contact + KYC basics. Status: `ACTIVE`, `DEACTIVATED`.
- **Policy** — contract between insurer and customer for one vehicle for a fixed term.
- **Claim** — request for indemnity under a policy for one incident.
- **Document** — evidence attached to a claim.
- **FraudAssessment** — risk evaluation of a claim, plus optional human review.
- **Notification** — message sent to a customer.

## Policy states

```
          purchase                cancel
 (new) ───────────▶ ACTIVE ───────────────▶ CANCELLED  (terminal — cannot be renewed, BR-03)
                     │   ▲
          end_date   │   │ renew (≤ 90 days grace, BR-11)
          passes     ▼   │
                    EXPIRED
```

| From | To | Trigger | Guard |
|---|---|---|---|
| — | ACTIVE | purchase | customer ACTIVE, vehicle valid |
| ACTIVE | ACTIVE | renew | ≤ 30 days before `end_date`; extends by 12 months |
| ACTIVE | EXPIRED | scheduler | `today > end_date` |
| EXPIRED | ACTIVE | renew | `today ≤ end_date + 90 days`; new term starts today |
| ACTIVE | CANCELLED | cancel | reason required |
| CANCELLED | * | — | **forbidden** |

Policy types: `COMPREHENSIVE` (own damage + third party), `THIRD_PARTY` (liability only — own-damage claims
are not payable).

## Claim lifecycle

```
SUBMITTED ──▶ IN_REVIEW ──▶ APPROVED ──▶ CLOSED
                   │
                   └──────▶ REJECTED ──▶ CLOSED
```

| From | To | Actor | Guards |
|---|---|---|---|
| — | SUBMITTED | CUSTOMER | BR-01, BR-02 (FIR number), BR-05, BR-06 |
| SUBMITTED | IN_REVIEW | ADJUSTER | — |
| IN_REVIEW | APPROVED | ADJUSTER | FIR document present if amount > ₹50,000 (BR-02); fraud review completed and CLEARED if required (BR-04) |
| IN_REVIEW | REJECTED | ADJUSTER | reason mandatory (BR-08) |
| APPROVED | CLOSED | ADJUSTER / SYSTEM | settlement recorded |
| REJECTED | CLOSED | ADJUSTER / SYSTEM | — |

Any other transition → `409 Conflict` (`invalid_state_transition`).

## Claim categories (classification taxonomy)
| Code | Meaning | Typical evidence |
|---|---|---|
| `COLLISION` | Accident with vehicle/object | photos, repair estimate, DL, RC |
| `THEFT` | Whole vehicle or parts stolen | **FIR always**, keys, RC |
| `FIRE` | Fire / explosion / self-ignition | photos, fire brigade report |
| `NATURAL_CALAMITY` | Flood, cyclone, earthquake, landslide | photos, news/met report |
| `VANDALISM` | Malicious damage, riots | photos, FIR |
| `GLASS_DAMAGE` | Windshield / window only | photos, invoice |
| `THIRD_PARTY_LIABILITY` | Injury / damage to a third party | FIR, MACT documents |
| `OTHER` | Not classifiable | manual triage |

Severity: `LOW` (≤ ₹25,000), `MEDIUM` (≤ ₹1,00,000), `HIGH` (> ₹1,00,000 or bodily injury / total loss / theft).

## Document types
`FIR`, `DRIVING_LICENCE`, `REGISTRATION_CERTIFICATE` (RC), `REPAIR_ESTIMATE`, `INVOICE`, `PHOTO`, `OTHER`,
`ACCIDENT_REPORT` (police spot report / surveyor report), and the *medical documents* `MEDICAL_REPORT`,
`HOSPITAL_BILL`, `DISCHARGE_SUMMARY` — accepted only on **injury claims** (`injury_involved = true`: owner-driver,
passenger or third party injured).
Mandatory set depends on category; `FIR` mandatory when amount > ₹50,000 or category ∈ {THEFT, THIRD_PARTY_LIABILITY}.

## Fraud indicators (flag codes)
| Code | Signal |
|---|---|
| `EARLY_CLAIM` | Incident within 30 days of policy start |
| `HIGH_AMOUNT_RATIO` | Claim ≥ 80 % of sum insured |
| `LATE_REPORTING` | Reported > 30 days after incident |
| `FREQUENT_CLAIMS` | ≥ 3 claims in last 12 months |
| `MISSING_FIR` | Amount > ₹50,000 without FIR number |
| `DUPLICATE_DOCUMENT` | Same document checksum seen on another claim |
| `NIGHT_INCIDENT_NO_WITNESS` | Incident 23:00–05:00 with no witness / police record |
| `INCONSISTENT_DESCRIPTION` | Narrative contradicts category or amount |
| `ABOVE_REVIEW_THRESHOLD` | Amount above configurable review threshold |

## Identifier formats (India)
- Mobile: `+91` optional, 10 digits starting 6–9.
- PIN code: 6 digits, first digit 1–9.
- Vehicle registration: `^[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}$` (e.g. `MH12AB1234`), spaces/hyphens stripped.
- FIR number: free text 3–50 chars (formats vary by state).
- PAN: `^[A-Z]{5}\d{4}[A-Z]$`.
