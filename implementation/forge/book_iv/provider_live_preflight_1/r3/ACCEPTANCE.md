# BA-49 R3 Acceptance Controls

File: `tests/test_forge_openrouter_r3.py` — exactly twelve controls, no skips,
no xfails. Measured with `python -m pytest tests/test_forge_openrouter_r3.py -q`.

| # | Control | Driver | Result |
|---|---|---|---|
| R3.1 | Unknown billing halts every subsequent outbound attempt | `test_r3_1_unknown_billing_halts_subsequent_outbound_attempts` | PASS |
| R3.2 | Reserve overrun halts every subsequent outbound attempt | `test_r3_2_reserve_overrun_halts_subsequent_outbound_attempts` | PASS |
| R3.3 | Real execution requires a spending ledger | `test_r3_3_real_execution_requires_spending_ledger` | PASS |
| R3.4 | Non-finite budgets and reserves rejected | `test_r3_4_non_finite_budget_and_reserve_rejected` | PASS |
| R3.5 | Reserve derived from validated pricing and token bounds | `test_r3_5_reserve_is_derived_from_validated_pricing` | PASS |
| R3.6 | Unauthorized provider fallback prohibited | `test_r3_6_unauthorized_provider_fallback_prohibited` | PASS |
| R3.7 | Genuine and adversarial suites separated | `test_r3_7_genuine_and_adversarial_suites_separated` | PASS |
| R3.8 | Adversarial injection never presented as genuine | `test_r3_8_adversarial_injection_not_presented_as_genuine` | PASS |
| R3.9 | Supported numerical case passes IV.5 | `test_r3_9_supported_numerical_case_passes_iv5` | PASS |
| R3.10 | Receipt covers every case | `test_r3_10_receipt_covers_every_case` | PASS |
| R3.11 | Presentation verification | `test_r3_11_presentation_verification` | PASS |
| R3.12 | Controlled-live persists its receipt | `test_r3_12_controlled_live_persists_receipt` | PASS |

## What each control proves

**R3.1** A response whose `usage.cost` is missing raises
`UnknownBillingExposure` (a `ProviderMalformedResponseError`), settles the failed
reserve, and halts the ledger. A subsequent `generate()` raises
`ProviderConfigurationError` with zero additional transport calls.

**R3.2** `settle_success` halts when reported cost exceeds the reserve, and a
reserve that would exceed the finite budget halts before the next call. The
second attempt makes no transport call.

**R3.3** A real adapter (`transport=None`) refuses before opening a client when
no ledger is supplied; `run_evaluation(live=True, ledger=None)` raises; the
operator harness returns a denial.

**R3.4** `SpendingLedger` rejects `inf`, `nan`, `-inf` and `bool`; the adapter
config rejects non-finite timeout or per-attempt reserve; `can_reserve(nan)`
returns `invalid conservative reserve`.

**R3.5** `validated_reserve` equals the schedule formula
(`prompt/1000*input + completion/1000*output`), rejects a revision mismatch and
non-finite/negative prices, and the offline config's reserve equals the derived
value.

**R3.6** A routing policy with `allow_fallbacks=True` is an unmet activation
requirement; the sent body always carries `allow_fallbacks: false`; a response
whose top-level `provider` is outside the approved order raises
`ProviderUnknownError`, while the approved provider is accepted.

**R3.7** Genuine cases are `GEN-01..08` with suite `genuine`; adversarial cases
are `ADV-01..08` with suite `adversarial_response_injection`; IDs are disjoint
and adversarial scripts are injected responses.

**R3.8** Genuine observations are all matched and carry only governed
package/draft refusal codes; no adversarial observation is presented as an
answer; the payload's `adversarial` flag always equals the suite; controlled-live
refuses an adversarial case list as offline-only.

**R3.9** `GEN-02` resolves a numeric link to a fully populated `EVIDENCE` item
(N=120, small-N flag, research period, OOS state, authorized `value: 58%`),
reaching `VALIDATED_ANSWER` with `numbers[0].value_text == "58%"` and an
`answer` presentation.

**R3.10** The merged offline receipt reports 16 expected / 16 observed / 0
missing / 0 duplicate, 8 genuine, 8 adversarial, `complete=True`.

**R3.11** A validated answer presents as `answer`, an IV.5 refusal as `refusal`,
both verified; gateway-boundary refusals never reach presentation. The receipt
records `presentation_verified=True`.

**R3.12** `run_controlled_live(path)` writes the JSON receipt even before
evaluating matches; the persisted file carries
`OPENROUTER_EVALUATION_RECEIPT_V1`, `mode=controlled-live`, 8 genuine cases and
complete coverage.
