# BA-49 R4 verdict

```
READY_FOR_FIRST_CONTROLLED_INFERENCE
```

## Basis

Starting HEAD `cb0fe76151c9aa23829b319bf64b7340727fa2c5`, CI run
`46543446372` (`test` SUCCESS, `postgres` SUCCESS), baseline
3,038 passed / 0 failed / 29 skipped.

Corrections verified:

1. The CLI composition builds the approved spending ledger and passes it to
   `controlled_live()`; the actual CLI entry path reaches the mocked HTTP
   transport, produces a validated answer, persists the receipt and exits 0.
2. Six distinct genuine questions replace the renamed shared-package cases;
   fabricated citations, malformed drafts, generation substitutions and
   dropped restrictions are offline adversarial controls.
3. The serialized request exposure (schema and headers included) is measured
   at 4,842 conservative prompt tokens, below the validated 8,192 bound and
   far above the withdrawn 512 assumption; the reserve is bound to the
   revision, model and provider, and an under-reserved or oversized request
   is rejected before transport.
4. The receipt requires a nonempty, exact, duplicate-free, complete,
   presentation-verified, unhalted population; non-transmitted cases are
   recorded separately; reserved exposure is not reported as billed cost;
   implementation identity, dataset digest and a redacted approval envelope
   are pinned.
5. Live routing requires the approved provider identity, prohibits
   fallbacks, and halts subsequent attempts on unresolved billing while
   preserving known charges.

## Measured

* R4 controls: 6 passed.
* Existing provider suites + frozen guard: 144 passed.
* Full regression: 3,044 passed / 0 failed / 29 skipped (baseline 3,038
  plus the six new R4 controls); log in `FULL_REGRESSION_R4.txt`.
* Offline receipt: 18/18 (6 genuine, 12 adversarial), all matched,
  presentation verified, committed exposure `$0.331776`, reported provider
  cost `$0.001`.
* CLI controlled-live receipt (mock transport): 6/6 genuine, all matched,
  presentation verified, committed exposure `$0.110592`, reported provider
  cost `$0.0006`, exit 0.
* Preflight: exit 0 with the complete synthetic configuration; exit 1 with
  no configuration; `controlled-live` exit 1 without operator approval.
* Pricing-bound evidence: `PRICING_BOUND_R4.json`.

## Not performed

No paid inference, no deployment, no citation redesign and no unrelated
implementation. The next action is the separately authorized first
controlled inference, not another architecture cycle.
