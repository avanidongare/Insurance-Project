# policy-service — Test Scenarios

Legend: **U** unit (`services/policy-service/tests/unit`), **I** integration (`services/policy-service/tests/integration`),
**X** cross-service (`tests/integration`), **C** contract (`tests/api-contract`).

| # | Scenario | Type | AC / Rule | Test |
|---|---|---|---|---|
| 1 | TP tariff — all 7 bands incl. boundaries (1000/1001, 75/76, 150/151, 350/351) | U | AC-POL-02 | `test_pricing.py::test_tp_tariff_bands` |
| 2 | Worked example premium 15,830.88; rounding half-up | U | AC-POL-01 | `test_pricing.py::test_worked_example` |
| 3 | Age factors 5/6/10/11/15 and refusal at 16 | U | AC-POL-04 | `test_pricing.py::test_age_factor_boundaries` |
| 4 | Registration normalisation & rejects | U | POL-BR-03 | `test_domain.py::test_registration_normalisation` |
| 5 | `add_years` / term end incl. 29 Feb | U | POL-BR-06 | `test_domain.py::test_term_end_dates` |
| 6 | Renewal windows: ACTIVE −31/−30/0 days; EXPIRED +90/+91; CANCELLED always refused | U | AC-POL-12..14 | `test_domain.py::test_renewal_rules` |
| 7 | Expiry transition only once; cancel state rules | U | POL-BR-09, 14 | `test_domain.py::test_expiry_and_cancel_rules` |
| 8 | Business date in IST across UTC midnight | U | POL-BR concepts | `test_domain.py::test_business_date_is_ist` |
| 9 | Consumer redelivery is a no-op | U | AC-POL-16 | `test_use_cases.py::test_customer_deactivated_idempotent` |
| 10 | Quote happy path + validation matrix | I | AC-POL-01..04 | `test_api_quotes.py` |
| 11 | Purchase happy path, events, history | I | AC-POL-05 | `test_api_policies.py::test_purchase_success` |
| 12 | Quote reuse / expiry / ownership | I | AC-POL-06 | `test_purchase_quote_rules` |
| 13 | Start-date window | I | AC-POL-07 | `test_purchase_start_date_window` |
| 14 | One ACTIVE policy per vehicle | I | AC-POL-08 | `test_one_active_policy_per_vehicle` |
| 15 | IDOR + adjuster + list filters | I | AC-POL-09 | `test_access_control_and_listing` |
| 16 | Read-repair expiry + single event | I | AC-POL-10 | `test_api_lifecycle.py::test_read_repair_expiry` |
| 17 | Expiry sweep job | I | AC-POL-11 | `test_expiry_sweep_job` |
| 18 | Renew ACTIVE window | I | AC-POL-12 | `test_renew_active_window` |
| 19 | Renew EXPIRED grace | I | AC-POL-13 | `test_renew_expired_grace` |
| 20 | Cancelled policy cannot be renewed (BR-03) | I | AC-POL-14 | `test_cancelled_policy_cannot_be_renewed` |
| 21 | Cancellation rules | I | AC-POL-15 | `test_cancel_rules` |
| 22 | Deactivated customer blocked | I | AC-POL-16 | `test_deactivated_customer_blocked` |
| 23 | Internal endpoint roles | I | AC-POL-17 | `test_internal_policy_lookup` |
| 24 | Token from customer-service accepted; deactivation flows over the bus | X | AC-POL-18, 16 | `tests/integration/test_customer_policy_flow.py` |
| 25 | OpenAPI ⇔ api-spec.md; problem+json | C | AR-09/10 | `tests/api-contract/test_policy_contract.py` |
| 26 | Probes / correlation id | I | AC-POL-19 | `test_api_lifecycle.py::test_probes_and_correlation` |
| 27 | Wording parser: packaged wordings load; duplicate id / unknown section / unknown category rejected | U | AC-POL-20 | `test_wordings.py::test_packaged_wordings_load`, `test_wording_parser_rejects_bad_input` |
| 28 | BM25 ranking: type isolation, category boost, zero-score drop, k limit, determinism | U | AC-POL-21, 22 | `test_wordings.py::test_search_ranking` |
| 29 | Search endpoint: SYSTEM-only, validation, empty result, query not logged | I | AC-POL-21..23 | `test_api_wordings.py` |
| 30 | Retrieval quality (recall@k of expected clauses on the coverage dataset) | AI eval | AC-POL-21 | `tests/ai-evals` (coverage_check runner) |
| 31 | Blob wording source: prefix/extension filtering, parse parity with local files, auth mode selection | U | AC-POL-24 | `test_wording_source.py` |
| 32 | Refresh keeps last good set; picks up a new version | U | AC-POL-25 | `test_wording_source.py` |
| 33 | Unreachable blob store at start-up → service up, search 503 | I | AC-POL-26 | `test_api_wordings.py::test_blob_source_unavailable` |
| 34 | Purchase / renew blocked without verified KYC; quote allowed | I | AC-POL-27 | `test_api_kyc_gate.py` |
| 35 | customer-service down → 503 on purchase | I | AC-POL-28 | `test_api_kyc_gate.py` |
| 36 | Access audit rows and ADMIN-only access log | I | AC-POL-29 | `test_api_kyc_gate.py::test_access_log` |
| 37 | Retrieval query builder (question + previous user turn) and reply assembly | U | AC-POL-33 | `test_assistant.py::test_retrieval_query_*` |
| 38 | Assistant use case: scope resolution, role check, citations only from passages, no-hit short-circuit | U | AC-POL-31, 32, 34 | `test_assistant.py` |
| 39 | Chat endpoint: rules answers, THIRD_PARTY own damage, no-match, follow-up, authorisation, validation | I | AC-POL-31…34 | `test_api_assistant.py` |
| 40 | LLM backend: uncited clause dropped; no citation / decision promise / failure / injection → rules answer | I | AC-POL-35 | `test_api_assistant.py::test_llm_*` |
| 41 | Question not logged; `ai_input` audit row on LLM call | I | AC-POL-36 | `test_api_assistant.py::test_question_not_logged_and_llm_audited` |
| 42 | `ai` rate-limit bucket; disabled assistant → 503 | I | AC-POL-37 | `test_api_assistant.py::test_rate_limit_and_disabled` |
| 43 | Agent rules/LLM backends + grounding guard | U | AC-POL-35 | `tests/unit/test_policy_assistant_agent.py` |
| 44 | Answer quality: answered accuracy, citation precision, retrieval recall, zero hallucination | AI eval | AC-POL-31…33 | `tests/ai-evals` (policy_assistant runner) |
