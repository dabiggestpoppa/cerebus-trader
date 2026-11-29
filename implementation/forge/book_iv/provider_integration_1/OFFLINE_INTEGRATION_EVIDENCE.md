# OFFLINE_INTEGRATION_EVIDENCE — BA-48

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Contract:** `OPENROUTER_PROVIDER_CONTRACT_V1`
**Mode:** Offline, mocked HTTP via injectable transport

---

## 1. Integration Path Exercised

The end-to-end harness (`tests/test_forge_openrouter_e2e.py`) exercises the
real path, with every mocked response travelling through the actual
`OpenRouterAdapter` response parser:

```
AuthorizedContextPackage
  → GatewayService (Book IV.4 gateway)
  → OpenRouterAdapter (Book IV transport, injectable mock transport)
  → synthetic httpx response (real response parser)
  → GatewayDraft (status = UNVALIDATED)
  → validate_answer (IV.5 validator)
  → ValidatedAnswer | GovernedAnswerRefusal
```

The adapter is **not** bypassed; no fake `LLMResponse` is injected directly
into the gateway.

---

## 2. E2E Scenarios (13 tests, all passing)

| # | Scenario | Result |
|---|---|---|
| 1 | Gateway retries retryable error, then succeeds | PASS |
| 2 | Non-retryable auth failure fails closed (no retry) | PASS |
| 3 | Budget refused before provider call (zero invocations) | PASS |
| 4 | Valid offline E2E → ValidatedAnswer | PASS |
| 5 | Unsupported evidence → IV.5 refusal (no bypass) | PASS |
| 6 | Unauthorized citation → gateway refusal | PASS |
| 7 | Historical evidence as current → CURRENT_DATA_UNAVAILABLE | PASS |
| 8 | Governed refusal rendering (bounded code/detail) | PASS |
| 9 | Provider-originated answer sets current-authority contract | PASS |
| 10 | Disabled adapter → governed unavailability | PASS |
| 11 | Missing credential cannot activate provider | PASS |
| 12 | Explicit model configuration required | PASS |
| 13 | No live endpoint contacted without activation | PASS |

---

## 3. Citation Containment

Provider-originated answers always pass through the actual IV.5 validator. No
deserialized caller-supplied `ValidatedAnswer` enters the harness as trusted
authority. Legacy ingestion is never selected for provider-originated answers.
Where a nested reference lacks canonical identity and exposure permission, it
is omitted with incomplete provenance disclosed.

Expanded citation display for the provider path is not disabled — the IV.5
validator governs all provider-originated answers.

---

## 4. No IV.2/IV.3 Redesign

This is a bounded integration safeguard. IV.2 and IV.3 are not reopened.
Evaluation V5 is not begun.

---

## 5. Observed Outcomes

All 13 E2E tests pass. All 42 adapter unit tests pass. Full repository
regression: 2,979 passed / 0 failed / 29 skipped.
