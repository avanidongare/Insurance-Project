# fraud-service — Test Scenarios

| # | Scenario | Type | AC / Rule | Test |
|---|---|---|---|---|
| 1 | Review state machine: NOT_REQUIRED/PENDING/COMPLETED, re-open after CLEARED, CONFIRMED_FRAUD final | U | AC-FRD-08, 09 | `test_domain.py::test_review_state_machine` |
| 2 | ClaimFacts parsed from event data; missing fields rejected | U | FRD-BR-02 | `test_domain.py::test_claim_facts_from_event` |
| 3 | Assessor fallback: primary fails → rules-fallback; null category skips consistency | U | AC-FRD-05, 06 | `test_assessor.py` |
| 4 | Consume claim.submitted → v1 + event; idempotent | I | AC-FRD-01, 02 | `test_api_assessments.py::test_claim_submitted_creates_assessment` |
| 5 | High-risk case flags and PENDING | I | AC-FRD-03 | `test_high_risk_claim_requires_review` |
| 6 | Configurable threshold | I | AC-FRD-04 | `test_amount_threshold_is_configurable` |
| 7 | Rules backend failure raises, nothing stored | I | AC-FRD-06 | `test_scoring_failure_raises_for_retry` |
| 8 | Duplicate-document re-assessment | I | AC-FRD-07, 12 | `test_api_reassessment.py` |
| 9 | Review flow + errors | I | AC-FRD-09 | `test_api_review.py::test_review_flow` |
| 10 | Re-open after new evidence; CONFIRMED_FRAUD final | I | AC-FRD-08 | `test_api_review.py::test_reopen_and_final` |
| 11 | Access control | I | AC-FRD-10 | `test_api_review.py::test_staff_only` |
| 12 | Queue filters and ordering | I | AC-FRD-11 | `test_api_assessments.py::test_review_queue` |
| 13 | Fraud review across claim/document/fraud services | X | AC-FRD-13 | `tests/integration/test_fraud_review_end_to_end.py` |
| 14 | OpenAPI ⇔ api-spec | C | AR-09 | `tests/api-contract/test_fraud_contract.py` |
| 15 | LLM omits factual flags → restored | U | AC-FRD-14 | `tests/ai-evals/test_llm_guardrails.py` |
| 16 | FRAUD_AI_BACKEND overrides AI_BACKEND | U | AC-FRD-15 | `tests/unit/test_assessor.py` |
| 17 | ai_input row only with an LLM backend; reads audited; ADMIN-only access log | I | AC-FRD-16 | `test_access_audit.py` |
