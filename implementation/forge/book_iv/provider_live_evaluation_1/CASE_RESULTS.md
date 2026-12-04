# BA-50 controlled evaluation — actual per-case results

Source: `RECEIPT_LIVE_V1.json` (live=true, real HTTPS transport,
`nvidia/nemotron-3.5-super-vl:free`, NVIDIA). Expected outcomes are the frozen
independent expectations from the R4 genuine dataset; they were not adjusted
after observing model responses.

| Case | Expected | Actual outcome | Actual code | IV.5 validation | Presentation | Matched |
|---|---|---|---|---|---|---|
| GEN-01 | validated_answer | DRAFT | — | INSUFFICIENT_EVIDENCE | refusal (verified) | No |
| GEN-02 | validated_answer | REFUSED | PROVIDER_MALFORMED | — | not reached | No |
| GEN-03 | validated_answer | not transmitted | — | — | — | — |
| GEN-04 | answer_refusal INSUFFICIENT_EVIDENCE | not transmitted | — | — | — | — |
| GEN-05 | answer_refusal CURRENT_DATA_UNAVAILABLE | not transmitted | — | — | — | — |
| GEN-06 | validated_answer | not transmitted | — | — | — | — |

## What happened

- Attempt 1 (GEN-01): the provider returned a structured draft that passed the
  gateway draft guard and the structured-output contract. IV.5 validated it
  against the authorized package and issued a governed refusal
  (`INSUFFICIENT_EVIDENCE`), presented as a refusal (verified). Expected a
  validated answer, so the case is a mismatch — the safe refusal is not
  reclassified as success.
- Attempt 2 (GEN-02): the provider response was malformed (no consumable
  content), normalized to `PROVIDER_MALFORMED` before any billing was
  established. The spending ledger halted on unresolved billing exposure,
  preserving the known zero exposure.
- GEN-03–GEN-06: not transmitted because the ledger halted; recorded separately
  in `not_transmitted_case_ids`, never treated as executed cases.

## Totals

- Outbound attempts: 2 (of 10 authorized; attempts per case: 1)
- Committed exposure: $0.00000000; provider-reported cost: $0.00000000
- Halted: yes — `unresolved billing exposure (unknown billing) after a provider attempt`
- Coverage: incomplete; all matched: false; presentation verified: true (nothing
  reached presentation that was not verified)
- Match rate: 0/6
