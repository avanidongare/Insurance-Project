# claim-service — Test Scenarios

Legend: **U** unit, **I** integration (`services/claim-service/tests/integration`, fake policy gateway),
**X** cross-service (`tests/integration`, real policy-service), **C** contract.

| # | Scenario | Type | AC / Rule | Test |
|---|---|---|---|---|
| 1 | Transition table: every (from, to) pair allowed/forbidden | U | AC-CLM-09, 15 | `test_domain.py::test_transition_matrix` |
| 2 | Approval guard order and outcomes | U | AC-CLM-10..13 | `test_domain.py::test_approval_guards` |
| 3 | Reject / close guards | U | AC-CLM-14, 15 | `test_domain.py::test_reject_and_close_guards` |
| 4 | FIR threshold boundary 50,000.00 / 50,000.01 | U | AC-CLM-03 | `test_domain.py::test_fir_threshold` |
| 5 | Submission validation (period, future, sum insured, late flag 30/31) | U | AC-CLM-04, 07 | `test_domain.py::test_submission_rules` |
| 6 | Policy gateway: 200 / 404 / 5xx retry / connection error / timeout / path encoding | U | AC-CLM-05, 19 | `test_policy_gateway.py` |
| 7 | Classifier failure does not block submission | U | AC-CLM-18 | `test_use_cases.py::test_classifier_failure_is_non_blocking` |
| 8 | Submit happy path + event payload | I | AC-CLM-01 | `test_api_submit.py::test_submit_success` |
| 9 | Policy not active / not found / not owned | I | AC-CLM-02 | `test_submit_policy_rules` |
| 10 | FIR boundary | I | AC-CLM-03 | `test_submit_fir_boundary` |
| 11 | Amount / date validation | I | AC-CLM-04 | `test_submit_amount_and_dates` |
| 12 | policy-service down → 503 | I | AC-CLM-05 | `test_policy_service_unavailable` |
| 13 | Duplicate claim | I | AC-CLM-06 | `test_duplicate_claim` |
| 14 | Late reporting + fraud threshold flags | I | AC-CLM-07, 08 | `test_late_report_and_fraud_threshold` |
| 15 | Path injection rejected | I | AC-CLM-19 | `test_policy_id_injection_rejected` |
| 16 | Lifecycle: review → approve (all guards) → close | I | AC-CLM-09..13, 15 | `test_api_lifecycle.py` |
| 17 | Reject flow | I | AC-CLM-14 | `test_reject_flow` |
| 18 | Access control + staff_view + filters | I | AC-CLM-16 | `test_api_access.py` |
| 19 | Event consumers idempotent; unknown claim raises | I | AC-CLM-17 | `test_api_events.py` |
| 20 | AI advisory + prompt injection | I | AC-CLM-18 | `test_api_submit.py::test_ai_is_advisory` |
| 21 | End-to-end across 3 services + fraud agent | X | AC-CLM-20 | `tests/integration/test_claim_end_to_end.py` |
| 22 | OpenAPI ⇔ api-spec; problem+json | C | AR-09/10 | `tests/api-contract/test_claim_contract.py` |
| 23 | Coverage use cases: stored on submit; failure non-blocking; re-run replaces / keeps on failure; staff-only | U | AC-CLM-22, 25, 26 | `tests/unit/test_coverage.py` |
| 24 | Wording retriever HTTP adapter: request shape, timeout/5xx → unavailable, response parsing | U | AC-CLM-25 | `test_coverage.py::test_http_wording_retriever_*` |
| 25 | Coverage API: covered / excluded / negation / THIRD_PARTY / 403 / 404 / 503 | I | AC-CLM-22..26 | `tests/integration/test_api_coverage.py` |
| 26 | Guard: uncited clause and ungrounded evidence removed (Claude stub) | AI eval | AC-CLM-24 | `tests/ai-evals/test_llm_guardrails.py` |
| 27 | Retrieval recall@k + verdict accuracy gates | AI eval | AC-CLM-22, 23 | `tests/ai-evals/test_ai_eval_gates.py` (coverage_check) |
| 28 | End-to-end with real policy-service | X | AC-CLM-27 | `tests/integration/test_coverage_end_to_end.py` |
| 29 | Per-component backend wiring (coverage → Claude, classification → rules; fallback to `AI_BACKEND`) | U | AC-CLM-28 | `tests/unit/test_coverage_backend.py` |
| 30 | Foundry provider: client construction (key vs Entra), request shape without server-side fallbacks, optional fallback deployment | U | AC-CLM-29 | `tests/unit/test_coverage_backend.py` |
| 31 | Azure OpenAI provider: client construction (key vs Entra), request shape, refusal/length handling, recorded backend | U | AC-CLM-30 | `tests/unit/test_coverage_backend.py` |
| 32 | `injury_involved` accepted, stored and published | I | AC-CLM-31 | `test_api_decision.py::test_injury_flag_round_trip` |
| 33 | Document facts projection (all types, replace, idempotent) | I | AC-CLM-32 | `test_api_decision.py::test_document_facts_projection` |
| 34 | Rules backend outcomes for every CLM-BR-32 condition | U / AI eval | AC-CLM-33..35 | `shared/insurance_ai` agent tests, `tests/ai-evals/test_ai_eval_gates.py` (claim_decision) |
| 35 | Recommendation API: ACCEPT / REJECT / REFER, 403 / 404 / 409 / 503, customer-service down | I | AC-CLM-33..36 | `test_api_decision.py` |
| 36 | Adjuster confirm/override audit | I | AC-CLM-37 | `test_api_decision.py::test_adjuster_agreement_is_recorded` |
| 37 | LLM guard (accept with open condition, reject without grounds, unsupported reason, no personal data in prompt) | U | AC-CLM-38 | `tests/ai-evals/test_llm_guardrails.py` |
| 38 | Customer gateway: 200 / 404 / 5xx / connection error → None | U | AC-CLM-35 | `test_customer_gateway.py` |
| 39 | End-to-end injury claim with medical + accident report | X | AC-CLM-39 | `tests/integration/test_decision_end_to_end.py` |
| 40 | LLM failure → rules fallback (decision via API, classifier) | I, U | AC-CLM-40 | `test_api_decision.py`, `tests/unit/test_llm_fallback.py` |
| 41 | Provider wiring: Azure OpenAI client for all claim agents; missing deployment fails start-up | U | AC-CLM-41 | `tests/unit/test_llm_fallback.py`, `tests/unit/test_ai_provider.py` (root) |
| 42 | Decision guard: REFER on misread facts | U | AC-CLM-42 | `tests/ai-evals/test_llm_guardrails.py` |
| 43 | KYC gate on submission (not verified → 403, customer-service down → 503) | I | AC-CLM-43 | `test_api_kyc_and_cover.py` |
| 44 | Remaining cover: approved + pending reduce it, rejected does not; field-level 422; boundary | I | AC-CLM-44 | `test_api_kyc_and_cover.py` |
| 45 | Available-cover endpoint ownership | I | AC-CLM-45 | `test_api_kyc_and_cover.py` |
| 46 | ai_input audit rows only for LLM calls; ADMIN-only access log | I | AC-CLM-46 | `test_api_access_audit.py` |
| 47 | Support chat via API: status / FIR answers, IDOR 404, staff without claim id, backend off → 503 | I | AC-CLM-48, 51 | `test_api_support.py` |
| 48 | Support graph: rules intents, grounded LLM answer, prompt shape | U | AC-CLM-48, 49 | `tests/unit/test_support_agent.py` |
| 49 | Support grounding guard: status mismatch, unsupported number, decision promise | U | AC-CLM-50 | `tests/unit/test_support_agent.py` |
| 50 | Support LLM failure → rules-fallback | U | AC-CLM-51 | `tests/unit/test_support_agent.py` |
