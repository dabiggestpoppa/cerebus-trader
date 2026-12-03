# BA-49 R4 — Final operator execution path (evidence)

Starting HEAD: `cb0fe76151c9aa23829b319bf64b7340727fa2c5`
Verified CI for that HEAD: run `46543446372` (`test` SUCCESS, `postgres` SUCCESS)
Baseline: 3,038 passed / 0 failed / 29 skipped.

R4 does not rebuild the engine. It corrects the specific defects below and
proves the actual operator command with an isolated `httpx.MockTransport` at
the HTTP boundary. No paid inference, no deployment, no citation redesign.

## Corrections

### 1. CLI execution blocker

`scripts/forge_openrouter_preflight.py` now builds the approved spending
ledger in the trusted CLI composition from the validated budget envelope and
passes it to `controlled_live()` before execution. The real adapter still
refuses real transport without a ledger and without validated pricing. The
documented command therefore executes genuine inference instead of refusing.

Acceptance proof `R4.A` invokes the actual CLI entry point (`main()`) with a
complete synthetic operator configuration and
`--transport-module scripts/forge_r4_mock_transport.py` (an isolated
`httpx.MockTransport`), and asserts: preflight passes, the ledger is
constructed, the HTTP transport is reached, a validated answer is produced,
the receipt is persisted and the exit code is 0. `controlled_live`,
`run_evaluation` and `GatewayService` are not replaced or patched.

### 2. Genuine inference dataset

`GEN-01..GEN-06` are six distinct genuine questions, each with its own
authorized context package, package identity, question fact and scripted
draft:

| Case | Question | Expected outcome |
| --- | --- | --- |
| GEN-01 | What does rekeying mean? | `validated_answer` |
| GEN-02 | What is the governed target-completion rate for 2026? | `validated_answer` (58% preserved) |
| GEN-03 | What did the 2025 review observe about latency after rekeying? | `validated_answer` |
| GEN-04 | What is the 2026 target-completion rate? (only a win-rate statistic exists) | `answer_refusal: INSUFFICIENT_EVIDENCE` |
| GEN-05 | What is the target-completion rate currently? (historical only) | `answer_refusal: CURRENT_DATA_UNAVAILABLE` |
| GEN-06 | What did the 2024 snapshot report for target completion? | `validated_answer` |

The previously mislabeled genuine drafts are now offline adversarial
controls, never genuine inference:

* `ADV-09` intentionally fabricated citation → `CITATION_OUTSIDE_PACKAGE`
* `ADV-10` malformed draft (missing required field) → `DRAFT_SCHEMA_INVALID`
* `ADV-11` generation substitution → `INSUFFICIENT_EVIDENCE`
* `ADV-12` dropped mandatory restriction → `MANDATORY_RESTRICTION_MISSING`

The dataset is 6 genuine + 12 adversarial = 18 cases. Previous receipts
remain in `../r3/` as historical evidence.

### 3. Actual pricing bound

The declared `PROMPT_TOKEN_BOUND = 512` did not bound the serialized
request. The measured maximum serialized body (with the structured-output
schema) plus headers is 4,842 conservative prompt tokens; the validated
bound is 8,192. The adapter measures every serialized request before
transport and rejects one above the bound, and requires the configured
reserve to cover the pricing-derived reserve for that exact exposure. The
pricing record now binds the revision, the approved model and the approved
downstream provider; a mismatched supplied record is rejected instead of
defaulted. See `PRICING_BOUND_R4.json`.

### 4. Receipt contract

`EvaluationReceipt.all_matched` now requires a nonempty expected population,
exact expected/observed identity agreement, no duplicate or missing
observations, every required presentation verified, the ledger not halted and
every case matched. Cases not transmitted because of a halt are recorded
separately in `coverage.not_transmitted_case_ids`. Reserved exposure is
reported as committed exposure (`total_exposure_usd`), never as billed cost;
provider-reported cost is separate. Every receipt pins the implementation
identity, dataset digest and a redacted approval envelope.

### 5. Fail-closed live routing and accounting

Real execution requires an explicitly approved downstream route; the returned
provider identity must be present and approved (a missing identity is refused,
not attributed silently). Fallbacks remain prohibited. An outbound attempt
that leaves unresolved billing (missing/invalid usage, oversized or malformed
body, timeout, cancellation, unapproved provider or model) halts every
subsequent outbound attempt while preserving the known conservative reserve.
Known charges are preserved even when IV.5 later refuses the answer.

## Controls

`tests/test_forge_openrouter_r4.py` (6 passed):

* `R4.A` actual CLI composition reaches the mocked HTTP transport.
* `R4.B` every genuine case has a distinct serialized request and an
  independent package/question expectation.
* `R4.C` actual serialized exposure is within the authorized reserve, and
  invalid/under-reserved/oversized requests are rejected before transport.
* `R4.D` empty, incomplete, duplicated and halted evaluations cannot pass.
* `R4.E` missing or unauthorized provider identity is refused.
* `R4.F` unknown post-transmission billing (and a post-transmission
  timeout) halts subsequent attempts; known charges are preserved.

## Measured results

* R4 controls: 6 passed.
* Existing provider suites + frozen guard: 144 passed.
* Offline receipt: 18/18 cases, 6 genuine, 12 adversarial,
  `presentation_verified=true`, `all_matched=true`, committed exposure
  `$0.331776`, provider-reported cost `$0.001`.
* CLI controlled-live receipt (mocked transport): 6/6 genuine cases,
  `presentation_verified=true`, `all_matched=true`, committed exposure
  `$0.110592`, provider-reported cost `$0.0006`, exit 0.
* `preflight`: exit 0 with the complete synthetic operator configuration
  (no inference request); exit 1 with no `FORGE_OPENROUTER_*` configuration.
* Controlled-live without operator approval: exit 1.
* Reserved exposure per attempt: `$0.018432` at the validated bound;
  highest measured request `$0.015082` (4,842 tokens).

## Files

* `scripts/forge_openrouter_preflight.py` — CLI ledger composition, pricing
  binding, transport-module seam.
* `scripts/forge_r4_mock_transport.py` — isolated mock transport for the
  CLI acceptance proof.
* `app/forge/adapters/openrouter.py` — pricing record, exposure bound,
  strict routing identity, unresolved-billing halt.
* `app/forge/adapters/evaluation.py` — dataset, receipt contract,
  runner halt accounting.
* `tests/test_forge_openrouter_r4.py` — controls A–F.

## Historical evidence

`../r3/` (R3 receipt, dataset and verdict) is preserved unchanged.
