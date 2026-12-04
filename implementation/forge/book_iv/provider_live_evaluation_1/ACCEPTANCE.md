# BA-50 acceptance outcome

## Receipt acceptance (`RECEIPT_LIVE_V1.json`)

| Requirement | Result |
|---|---|
| Nonempty observation population | Yes (2 observations) |
| Exact expected population (6 GEN cases) | No — only GEN-01 and GEN-02 observed |
| No duplicates / no missing | No missing among observed; GEN-03–GEN-06 recorded as not transmitted |
| Every required presentation verified | Yes (`presentation_verified: true`) |
| Not halted | No — ledger halted on unknown billing after GEN-02 |
| Every case matched | No — GEN-01 and GEN-02 both mismatched |
| `all_matched` | **false** |

Result: the live evaluation did **not** pass receipt acceptance.

## Controlled evaluation

**FAIL** — 0 of 6 expected cases matched; 2 executed, 4 not transmitted.

## Regression (no code change after the full regression run)

Full repository regression: **3,048 passed / 0 failed / 29 skipped**
(baseline 3,044 plus the 4 BA-50 adapter tests). Run before this evaluation;
the tree is unchanged since.
