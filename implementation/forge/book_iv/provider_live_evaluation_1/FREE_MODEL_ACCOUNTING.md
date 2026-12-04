# BA-50 free-model accounting compatibility

The selected route (`nvidia/nemotron-3.5-super-vl:free` via NVIDIA) is a
verified zero-price route: input $0/1K, output $0/1K, `usage.cost` observed as
0 in every response. The R4 pricing contract was found incompatible with a
zero-price route in two places, both corrected narrowly (BA-50 section 4):

1. `AttemptPricing.reserve_usd()` previously rejected a derived reserve of 0
   ("must be finite and positive"). A verified zero-price route derives an
   honest zero reserve; the check now rejects only negative or non-finite
   values. Zero is never fabricated for a priced route.
2. `missing_live_activation_requirements()` and `preflight_problems()`
   previously required `max_attempt_cost_usd > 0` unconditionally. A zero
   internal accounting allowance is now admitted only when the bound pricing
   record prices both directions at zero; a paid route still requires a
   positive reserve.

## Safeguards preserved (all verified behaviour, not relaxed)

- Mandatory spending ledger: constructed in the CLI before any real attempt
  (budget $5.00, max 10 attempts, 1 attempt per case).
- Known zero reported cost distinguished from missing cost: a genuine
  reported zero is accepted; missing or invalid accounting is unknown billing
  and halts the ledger immediately.
- Immediate halt on any nonzero reported charge: reserve overrun halts
  `settle_success`.
- Immediate halt on unknown billing: a provider attempt with no established
  billing halts every subsequent outbound attempt. Demonstrated live:
  GEN-02's malformed response left billing unresolved, the ledger halted, and
  GEN-03–GEN-06 were not transmitted (recorded separately).
- No paid fallback: `allow_fallbacks: false`; the adapter never retries or
  falls back.
- No relaxation for paid models: the zero-reserve allowance requires both
  pricing directions to be exactly zero and a bound pricing record.

## Accounting distinction

The internal accounting allowance ($0.00 reserved per attempt, $0.00 spent)
is not authorized provider expenditure and authorizes no paid request. The
provider-reported cost is $0.00000000; committed exposure and reported cost
are tracked separately (`cost_basis: COMMITTED_EXPOSURE_NOT_BILLED_COST`).
