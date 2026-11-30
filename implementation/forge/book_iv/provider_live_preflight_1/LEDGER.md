# BA-49 R2 — Conservative spending ledger

`app/forge/adapters/openrouter.py::SpendingLedger` reserves spending exposure
before every actual provider attempt. It is Book IV accounting; the frozen
`app/forge/ask_cerebus/llm_gateway` contract is not modified.

## Rules (implemented)

- **Reserve before the attempt.** `can_reserve(reserve)` is evaluated before the
  transport call. `reserve = config.max_attempt_cost_usd` — the operator-declared
  conservative worst case for one attempt.
- **Unknown exposure halts.** If the reserve cannot be bounded (`None`), the
  ledger halts and the adapter raises `ProviderConfigurationError` *before* any
  transport call. For live activation `max_attempt_cost_usd > 0` is mandatory, so
  unknown exposure is structurally impossible in an activated composition.
- **Aggregate attempt cap.** `attempts >= max_attempts` halts further execution.
- **Per-case cap.** The composition runs each case once with a single-attempt
  route candidate (`max_attempts=1`), so no case exceeds one attempt.
- **Reserve exceeds budget halts.** `spent + reserved + reserve > max_total_usd`
  halts before the call.
- **Failed attempts retain exposure.** On any failure `settle_failure` moves the
  reserve into `spent_usd` (a failed attempt may still be charged) — it is never
  released.
- **Successful attempts settle conservatively.** `settle_success` charges
  `max(reserve, reported_cost)` and records the reported cost separately.

## No negative cost

`LLMUsage.cost_usd` is only ever non-negative and finite. Missing, negative,
NaN, infinite or boolean cost (and inconsistent token totals) are rejected as
`ProviderMalformedResponseError` *before* a successful `LLMResponse` exists. A
genuine reported `0.0` is accepted. The former `UNKNOWN_COST_USD = -1.0`
sentinel is removed.

## Observed behavior (offline, `RECEIPT_OFFLINE.json`)

- 16 attempts reserved; total reported provider cost `$0.0008`.
- Operational failures (`OPS-01`..`OPS-08`) each record `settle_failure`
  exposure and no successful usage.
- No attempt ever produced a negative or unknown cost in a successful response.
