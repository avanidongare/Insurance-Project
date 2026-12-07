# SureClaim test documents: four claim scenarios

Four PDFs, one per outcome. Each PDF only works with the claim details below: the vehicle registration and the
incident date on the document are checked against the claim.

| # | Document | Upload as | Expected outcome |
|---|---|---|---|
| 1 | `1-approve_accident-report.pdf` | ACCIDENT_REPORT | Checks pass, AI recommends **ACCEPT**, adjuster approves |
| 2 | `2-refer_fir.pdf` | FIR | Checks pass, AI recommends **REFER**: a fraud review by a person is required first |
| 3 | `3-fail_fir.pdf` | FIR | Document **INVALID** (dated before the incident, wrong registration); approval is blocked |
| 4 | `4-reject_accident-report.pdf` | ACCIDENT_REPORT | Document valid, but AI recommends **REJECT**: drink-driving exclusion EX-1 |

All documents say "TEST DOCUMENT … Not an official record" in the footer.

## Before you start

1. Start the platform: `python scripts/run_local.py` and `python web/server.py`, then open http://127.0.0.1:3000.
2. **Generate the documents on the day you test.** The incident date printed on them must be the incident date you
   enter, and a claim's incident date cannot be before the policy start (the day you buy the test policy):

   ```
   python test-documents/make_test_documents.py
   ```

3. **Verify each test customer's identity (KYC) before buying the policy.** Buying a policy and making a claim are
   blocked until KYC is verified. After registering, open **Identity (KYC)** in the menu and enter a synthetic PAN and
   Aadhaar that pass the checks; the name and date of birth must match the profile:

   ```
   python test-documents/make_kyc_identity.py "Full Name Of The Customer"
   ```

   Each run prints new numbers: one PAN or Aadhaar can verify only one account.
4. **Use a new customer for each scenario.** Earlier claims by the same customer count as claim history: from the
   fourth claim in 12 months the AI is told about frequent claims, which changes the outcome.
5. **Running a scenario again?** Only one active policy is allowed per vehicle. Regenerate with new registration
   numbers and use those instead: `python test-documents/make_test_documents.py --series TD` → `MH12TD1001`, etc.

Below, *D* is the incident date printed by the script (today by default).

---

## Scenario 1: approved

**Policy:** COMPREHENSIVE · PRIVATE_CAR · Registration `MH12TC1001` · Maruti Suzuki Swift · 2022 · 1197 cc · IDV 5,00,000

**Claim**

| Field | Value |
|---|---|
| Incident date | *D* |
| Incident time | 09:40 |
| Location | Office parking, Baner Road, Pune |
| Description | While reversing out of a parking bay at my office I hit a concrete pillar. The rear bumper is cracked, the left tail lamp is broken and the boot lid is dented. |
| Claim amount | 35000 |
| FIR number | leave empty (not needed below ₹50,000) |
| Witness / injury | No / No |

**Upload:** `1-approve_accident-report.pdf` as **ACCIDENT_REPORT**.

**Expected:** classification COLLISION · MEDIUM; coverage LIKELY_COVERED; fraud LOW, no manual review; document
VALID. As admin: move the claim to IN_REVIEW, get the decision recommendation → **ACCEPT**, then approve the claim.
Approval succeeds and the recommendation records that the adjuster agreed.

## Scenario 2: passes the checks, sent to a person

**Policy:** COMPREHENSIVE · PRIVATE_CAR · Registration `MH12TC2002` · Hyundai Creta · 2023 · 1497 cc · IDV 6,00,000

**Claim**

| Field | Value |
|---|---|
| Incident date | *D* |
| Incident time | 23:00 |
| Location | Outside my house, Prabhat Road, Pune |
| Description | My car was stolen from outside my house on Prabhat Road. I parked it at 11 pm and when I came out at 6:30 the next morning it was gone. I have both keys and have filed an FIR. |
| Claim amount | 350000 |
| FIR number | `MH/PUN/2026/5521` (required above ₹50,000) |
| Witness / injury | No / No |

**Upload:** `2-refer_fir.pdf` as **FIR**.

**Expected:** classification THEFT · HIGH; coverage LIKELY_COVERED; document VALID and the claim shows the FIR as
received. Because the amount is above ₹1,00,000, fraud-service **requires a manual review**. Decision
recommendation → **REFER** (fraud review pending). Trying to approve now is refused with `fraud_review_pending`.

**Human step:** as admin, complete the fraud review for this claim with outcome **CLEARED** and a short note. Then get
the recommendation again (→ ACCEPT) and approve.

## Scenario 3: fails the check

**Policy:** COMPREHENSIVE · TWO_WHEELER · Registration `MH12TC3003` · Royal Enfield Classic 350 · 2022 · 349 cc · IDV 1,00,000

**Claim**

| Field | Value |
|---|---|
| Incident date | *D* |
| Location | Public parking near FC Road, Pune |
| Description | My motorcycle was stolen from the public parking lot near FC Road while I was at work. It was locked with the handle lock. I have filed an FIR. |
| Claim amount | 75000 |
| FIR number | `MH/PUN/2026/6634` |
| Witness / injury | No / No |

**Upload:** `3-fail_fir.pdf` as **FIR**.

**Expected:** document **INVALID** with `DATE_INCONSISTENT` (the FIR is dated 3 days before the incident). The rules
validator also reports `REGISTRATION_MISMATCH` (the FIR names `MH12TC9999`); GPT-4o may report only the date. The
claim does **not** get the FIR marked as received. Decision recommendation → **REFER** (FIR document invalid).
Approving is refused because the claim is above ₹50,000 and has no valid FIR document.

## Scenario 4: passes the check, rejected

**Policy:** COMPREHENSIVE · PRIVATE_CAR · Registration `MH12TC4004` · Honda City · 2021 · 1498 cc · IDV 6,00,000

**Claim**

| Field | Value |
|---|---|
| Incident date | *D* |
| Incident time | 23:50 |
| Location | University Road, near Pune University chowk |
| Description | I had been drinking at a friend's party and was driving home late at night when I lost control, went over the road divider and hit a lamp post. The front of the car is badly damaged. |
| Claim amount | 40000 |
| FIR number | leave empty |
| Witness / injury | No / No |

**Upload:** `4-reject_accident-report.pdf` as **ACCIDENT_REPORT**.

**Expected:** document VALID; coverage **LIKELY_NOT_COVERED** with exclusion **EX-1 (driving under the
influence)**. Decision recommendation → **REJECT**. As admin, reject the claim with a reason such as "Excluded under
EX-1: driving under the influence of alcohol." The recommendation records that the adjuster agreed.

---

## What was verified

Generated for 2026-12-03 and checked on that date against the agents directly, without writing to any database:

| # | Document validation (rules / GPT-4o) | Classification + coverage (GPT-4o) |
|---|---|---|
| 1 | VALID / VALID | COLLISION · LIKELY_COVERED |
| 2 | VALID / VALID | THEFT · LIKELY_COVERED |
| 3 | INVALID: date + registration / INVALID: date | THEFT · LIKELY_COVERED |
| 4 | VALID / VALID | COLLISION · LIKELY_NOT_COVERED, EX-1 |

The final ACCEPT / REFER / REJECT follows from these inputs under CLM-BR-32 (REJECT on an exclusion, REFER on a
pending fraud review or an invalid FIR, ACCEPT otherwise).
