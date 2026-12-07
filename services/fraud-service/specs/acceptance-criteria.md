# fraud-service — Acceptance Criteria

| ID | Scenario | Rules |
|---|---|---|
| AC-FRD-01 | **Given** a `claim.submitted` for a ₹18,000 claim on a 2-year-old policy **When** consumed **Then** assessment v1 is stored (LOW, no flags, `review_status = NOT_REQUIRED`) and `fraud.assessed {assessment_version: 1, requires_manual_review: false}` is published. | FRD-BR-01, 11 |
| AC-FRD-02 | **Given** the same event delivered twice, or a second `claim.submitted` for the same claim **Then** only one assessment and one `fraud.assessed`. | FRD-BR-01 |
| AC-FRD-03 | **Given** a claim with incident 15 days after policy start, ₹4,80,000 of ₹5,00,000, 01:30, no witness, no FIR **Then** flags EARLY_CLAIM, HIGH_AMOUNT_RATIO, MISSING_FIR, NIGHT_INCIDENT_NO_WITNESS, ABOVE_REVIEW_THRESHOLD, score 70 HIGH, `review_status = PENDING`. | BR-04 |
| AC-FRD-04 | **Given** `FRAUD_REVIEW_AMOUNT_THRESHOLD = 50000` **Then** a clean ₹60,000 claim requires review; with the default it does not. | **BR-04**, FRD-BR-03 |
| AC-FRD-05 | **Given** a claim whose `category` is null **Then** no INCONSISTENT_DESCRIPTION flag is raised. | FRD-BR-02 |
| AC-FRD-06 | **Given** the configured backend raises **Then** the assessment is still produced with `backend = rules-fallback`; if the rules backend also fails the handler raises and nothing is stored. | FRD-BR-04 |
| AC-FRD-07 | **Given** an assessed claim **When** `document.uploaded {duplicate_document: true}` arrives **Then** v2 is stored with DUPLICATE_DOCUMENT (+30), trigger `DUPLICATE_DOCUMENT`, `fraud.assessed {assessment_version: 2}` published; `duplicate_document: false` → nothing; same duplicate event again → no-op; unknown claim → raises. | FRD-BR-05 |
| AC-FRD-08 | **Given** a review CLEARED on v1 **When** a re-assessment v2 requires review **Then** `review_status` returns to PENDING; after CONFIRMED_FRAUD it stays COMPLETED/CONFIRMED_FRAUD. | FRD-BR-06 |
| AC-FRD-09 | **Given** an ADJUSTER **When** reviewing with CLEARED and notes **Then** 200 COMPLETED, review recorded with version, `fraud.review_completed` published; reviewing again → 409 `review_already_completed`; notes "ok" → 422; unknown claim → 404. | FRD-BR-07 |
| AC-FRD-10 | **Given** a CUSTOMER token **Then** every endpoint → 403; no token → 401. | FRD-BR-08 |
| AC-FRD-11 | **Given** several assessments **When** listing with `review_status=PENDING` **Then** only pending ones, highest score first; `risk_level` and `requires_manual_review` filters work. | FRD-BR-09 |
| AC-FRD-12 | **Given** v1 and v2 **Then** `versions` lists both with trigger, backend and score; assessment detail shows the latest. | FRD-BR-10 |
| AC-FRD-13 | **End-to-end:** a ₹1,50,000 claim requires review; adjuster CLEARS in fraud-service; a duplicate FIR upload re-opens it; claim approval is blocked (`fraud_review_pending`) until a second CLEARED review of v2, then succeeds. | BR-04, claim-service v1.2 |
| AC-FRD-14 | **Given** the LLM backend omits factual flags (FREQUENT_CLAIMS, DUPLICATE_DOCUMENT) **Then** they are raised from the facts, the score equals the rules score and `omitted_flag:<CODE>` is audited (FRD-BR-13) |
| AC-FRD-15 | **Given** `AI_BACKEND=llm` and `FRAUD_AI_BACKEND=rules` **When** the service starts **Then** fraud scoring uses the rules backend and no LLM client is built (FRD-BR-04) |
| AC-FRD-16 | **Given** `FRAUD_AI_BACKEND=llm` **When** `claim.submitted` is consumed **Then** one `ai_input` row for the claim is recorded; with `rules` none. Review and queue reads are recorded; GET /access-log is ADMIN only. | FRD-BR-14, SEC-12 |
| AC-FRD-17 | **Given** any `/api/v1` request **When** it completes **Then** it carries the SEC-15 headers; a body that is not JSON on the review endpoint returns 415. | FRD-BR-15, SEC-15 |
