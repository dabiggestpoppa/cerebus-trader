# BA-51 — Application Acceptance Evidence

Every row below is exercised over HTTP through `fastapi.testclient.TestClient`
against the mounted router and the exported composition, i.e. the application's
behavior, not a component's. Test module:
`tests/test_forge_ask_cerebus_api.py` (18 tests, all passing).

## A. The fourteen application acceptance requirements

| # | Requirement | Evidence (test) | Observed |
|---|-------------|-----------------|----------|
| 1 | The connected endpoint exists at a documented path | `test_supported_canonical_question_returns_a_validated_answer` | `POST /forge/v1/ask` → 200 |
| 2 | Authentication is required and uniform | `test_authentication_is_mandatory`, `test_invalid_credential_is_indistinguishable_from_absent`, `test_malformed_credential_scheme_is_refused` | 401 `AUTHENTICATION_REQUIRED`, no detail |
| 3 | Authorization uses a trusted `AuthorizationContext` | `test_authenticated_role_without_capability_is_forbidden` | 403 `CAPABILITY_REQUIRED`, `corpus.read.member` |
| 4 | Malformed input is refused before interpretation | `test_blank_query_is_refused_at_the_boundary`, `test_missing_query_field_is_refused` | 422 `MALFORMED_REQUEST` |
| 5 | A supported canonical question is answered through the chain | `test_supported_canonical_question_returns_a_validated_answer` | `VALIDATED_ANSWER`, sections + citations + plan/package/route ids |
| 6 | A supported numerical question presents an authorized number | `test_supported_numerical_question_presents_an_authorized_number` | number linked into the authorized citation surface |
| 7 | Insufficient evidence produces a governed refusal, not an answer | `test_insufficient_evidence_is_a_governed_refusal_not_an_answer` | `GOVERNED_REFUSAL`, `INSUFFICIENT_EVIDENCE`, findings named |
| 8 | A current-market question with no market provider invents nothing | `test_current_market_question_with_unavailable_market_data_is_governed` | 502 `PROVIDER_REFUSAL`, no answer content |
| 9 | Provider failure is handled with a safe payload | `test_provider_failure_is_handled_without_leaking_internals` | 502, no traceback/token/prompt |
| 10 | Beginner, Operator and Researcher presentation all work | `test_presentation_depth_follows_the_audience` | `BEGINNER` / `OPERATOR` / `RESEARCHER` |
| 11 | Answers are deterministic | `test_answer_is_deterministic_across_repeated_requests` | identical `answer_id`, sections, claims, citations, numbers |
| 12 | Dependency readiness is reported from actual state | `test_readiness_reports_actual_dependency_status` | corpus generation, services, provider mode, auth |
| 13 | No credential or prompt material is echoed | `test_no_credential_or_prompt_material_is_echoed` | token/`Authorization`/`Bearer` absent |
| 14 | Responses are non-cacheable and correlated | `test_responses_are_not_cacheable`, `test_request_id_is_honoured_when_well_formed` | `Cache-Control: no-store`, `X-Request-Id` honoured |

## B. Chain integrity

- `test_offline_draft_is_derived_from_the_package_only` proves the injected
  deterministic provider composes its draft exclusively from authorized
  package references: every claim source ref, numeric link and citation is in
  the package. It cannot assert an unauthorized fact.
- The governed refusal in row 7 is produced by the **real** IV.5 validator
  (`INSUFFICIENT_EVIDENCE`), not by the endpoint.
- The routes module `app/forge/service/routes.py` is untouched; its pin and the
  IV.6 evaluation guard still pass.

## C. What is not proved

- Live provider behavior. No live inference was executed; the offline provider
  is deterministic by construction.
- A durable database: the local composition uses the in-memory persistence
  port, so sessions and canonical state do not survive process restart.
- Public deployment, TLS, rate limiting and multi-user isolation beyond the
  authenticated capability check.
