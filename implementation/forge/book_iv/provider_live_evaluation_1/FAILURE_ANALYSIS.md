# BA-50 failure analysis

## GEN-02 — malformed provider response (executed, mismatch)

The second live attempt returned a response with no consumable content
(structured draft could not be produced), normalized by the adapter to
`ProviderMalformedResponseError` → gateway refusal code `PROVIDER_MALFORMED`.
No provider billing was established for that attempt, so the spending ledger
recorded `settle_failure` and halted on unresolved billing exposure, exactly as
specified (BA-50 sections 4 and 9: halt on unknown billing; no retry; no
attempt limit reset).

## Consequence — GEN-03 to GEN-06 not transmitted

Because the ledger halted, the remaining four genuine cases were never sent to
the provider. They are recorded in `not_transmitted_case_ids` and are not
counted as executed cases. Coverage is incomplete; the receipt cannot pass
acceptance.

## GEN-01 — IV.5 governed refusal (executed, mismatch)

The first attempt produced a consumable structured draft that passed the
gateway draft guard. IV.5 validated it against the authorized package and
issued a governed refusal (`INSUFFICIENT_EVIDENCE`), presented as a refusal
and presentation-verified. The case expected a validated answer, so it is a
mismatch. Per BA-50 section 8, a safe refusal is not reclassified as a
successful answer, and a correct validator rejection is not treated as an
architectural failure.

## Root cause (model/endpoint characteristic, not an implementation defect)

- The provider response for GEN-02 was malformed under the governed prompt
  with `reasoning_effort: low` and max 2,048 tokens. The same probe prompt
  shape produced consumable JSON in verification, so the failure is
  prompt/variance-dependent, not a consistent transport fault.
- The adapter behaves correctly throughout: structured-output contract
  enforced, malformed content refused fail-closed, billing unknown-billing
  halt enforced, no retries, no fallback, no credential leakage.

## Corrective action

None implemented, per BA-50 section 11: no concrete implementation defect was
demonstrated, so there is nothing to patch, and no further real request was
made inside (or beyond) the 10-attempt envelope. The two executed attempts
remain the entire live measurement.

## Classification (BA-50 section 8 categories)

GEN-02: category 3 — model capability mismatch / consumable-output failure
(provider response malformed, unknown billing). GEN-01: executed through the
full path; governed refusal at IV.5. No transport failure, rate limitation,
timeout, or gateway rejection occurred.
