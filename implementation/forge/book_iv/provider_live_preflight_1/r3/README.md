# BA-49 R3 — First-Inference Release Candidate

Starting HEAD: `64f71091768353e2acc94537b4590df8632f8078`
Baseline: 3,026 passed / 0 failed / 29 skipped.

R3 hardens the executable pathway delivered in R2 and adds the acceptance
controls required before the first controlled inference. No paid inference,
deployment, citation redesign or unrelated implementation was performed.

## Mandatory corrections

| # | Correction | Where |
|---|---|---|
| 1 | Unknown billing or reserve overrun halts every subsequent outbound attempt immediately | `app/forge/adapters/openrouter.py` (`UnknownBillingExposure`, `SpendingLedger.halt`) |
| 2 | Real execution requires a spending ledger | adapter (`self._live`), `run_evaluation(live=True)`, `controlled_live` |
| 3 | Finite budgets and validated pricing-derived reserves | `PricingSchedule`, `validated_reserve`, finite `SpendingLedger` |
| 4 | Unauthorized provider fallback prohibited | activation `routing_policy.allow_fallbacks is False`, forced `allow_fallbacks=False`, response `provider` check |
| 5 | Genuine inference separated from adversarial response injection | `GEN-*` vs `ADV-*` suites; adversarial offline-only |
| 6 | Supported numerical case that passes IV.5 | `GEN-02` (evidence item with N/period/OOS and authorized `value` fact) |
| 7 | Receipt coverage, presentation verification, controlled-live receipt persistence | `EvaluationReceipt.coverage`, `presentation_verified`, `run_controlled_live(--receipt)` |
| 8 | Twelve required R3 acceptance controls | `tests/test_forge_openrouter_r3.py` |
| 9 | Exact operator configuration and commands | `OPERATOR_CONFIG.md` |
| 10 | Full regression, fast-forward push, both hosted CI jobs | final report |

## Dataset

`DATASET_R3.json` contains 16 frozen synthetic cases:

- **Genuine inference (8)**: `GEN-01` valid answer, `GEN-02` supported numerical
  answer, `GEN-03` unauthorized citation, `GEN-04` unsupported number,
  `GEN-05` historical-as-current, `GEN-06` empty draft, `GEN-07` schema-invalid
  draft, `GEN-08` dropped restriction.
- **Adversarial response injection (8)**: `ADV-01` timeout, `ADV-02` malformed
  JSON, `ADV-03` HTTP 429, `ADV-04` missing cost, `ADV-05` negative cost,
  `ADV-06` truncated finish reason, `ADV-07` unapproved model, `ADV-08`
  over-limit body.

Adversarial controls run only through `httpx.MockTransport` with an isolated
ledger per case. Controlled-live refuses any case whose suite is adversarial.

## Evidence index

- `ACCEPTANCE.md` — the twelve controls and measured results.
- `OPERATOR_CONFIG.md` — exact environment and commands.
- `DATASET_R3.json` — frozen synthetic dataset.
- `RECEIPT_OFFLINE_R3.json` — 16/16 matched, coverage complete, presentation
  verified, provider cost `$0.0008`.
- `VERDICT.md` — definitive verdict and open gates.
