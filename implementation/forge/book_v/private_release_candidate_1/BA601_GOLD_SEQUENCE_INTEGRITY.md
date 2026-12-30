# BA-60.1 — Gold Sequence Integrity and Real M5 Activation

## Delivery identity

| Item | Value |
|---|---|
| Branch | `ba59-gold-intelligence` (PR #16 against `forge`; not merged) |
| Required starting SHA | `d3e69c9e8fa140402a9c5042f7949bf195dde87e` |
| Preserved `origin/forge` | `3d1da48b72e3daa9010d56cd74bdc52a05946ba0` |
| Private staging | WSL2 Ubuntu 24.04, rootless Podman, `http://127.0.0.1:8443` |

No live inference, paid feed, live market connection, order execution, new
instrument or architecture redesign was activated. Raw market data stays
outside Git.

## Phase 1 — Operator data acquisition, verification and reconciliation

### Missing operator archive

`CEREBUS_BA60_Gold_Audit.zip` (and its `audit.json`, `overlap_conflicts.csv`,
`reproduce_ba60.py`, `reproduced.txt`, `README.txt`) was **not present** in the
workspace data, Downloads, Documents, Desktop, Temp or WSL locations. Its
absence is reported as the exact missing input. The two original
`XAUUSD.PRO` MT5 M5 CSV archives were found in the operator's Downloads
directory and copied outside Git to
`C:\Users\wifik\Desktop\larger-lab\data\ba601_gold_audit\raw\`. No raw file is
committed.

### Independent verification (before any import)

| Archive | Rows | Raw file SHA-256 | Normalized range UTC |
|---|---:|---|---|
| `XAUUSD.PRO_M5_202601020100_202612291955.csv` | 55,661 | `4beaec5636ca868b2879234c2e2f17ce4088fa1ecf0553ad749cbd91577e8a7a` | 2026-01-01T23:00Z → 2026-12-29T17:50Z |
| `XAUUSD.PRO_M5_202610010100_202612291955.csv` | 17,233 | `97a1bb6c99e6d1432226f4fbb8846a1079f461f071df8443b6c500561c80fa8d` | 2026-09-30T23:00Z → 2026-12-29T17:50Z |

Independent union/reconciliation counts match the expected review numbers
exactly:

- input rows 55,661 + 17,233 = 72,894
- overlapping timestamps 2,647
- unique raw timestamps 70,247
- exact identical overlaps (de-duplicated) 2,308
- OHLC conflicts 144
- non-price conflicts 195 (tick volume only; 327 overlaps differ in tick volume)
- total quarantined conflicts 339
- canonical reconciled M5 bars 69,908

### Broker clock

The supported convention is `America/New_York+07:00`: subtract 7 hours from
the naive broker wall time, then interpret the result in
`America/New_York` with US DST rules. Independent calendar checks found
0 non-holiday closure violations under NY+7, compared with 1,949 under fixed
UTC+2, 996 under UTC+3 and 236 under Europe/Athens. DST is exercised by tests
(winter 17:00 broker → 15:00 UTC; summer 17:00 broker → 14:00 UTC).

Clock alignment provenance is explicit: defaults to `INFERRED_ALIGNMENT` with
`broker_confirmed=false`; `--broker-confirmed` sets `BROKER_CONFIRMED`. The
real import uses the inferred alignment because no broker statement was
supplied.

### Reconciliation and quarantine policy

Policy identifier: `QUARANTINE_CONFLICTING_TIMESTAMPS_V1`.

- Exact-identical overlap: de-duplicated once, both source identities kept in
  the summary (`exact_overlap_sources`).
- Any OHLC or non-price conflict: the timestamp is removed from the canonical
  price series and quarantined; both observations are preserved in the
  conflict ledger with source identity, file hash, prices and non-price fields.
- No archive wins silently. Resulting missing M5 slots propagate into
  coverage missing slots, M5 session completeness and aggregated H1/H4/D1
  incomplete-bucket checks. Incomplete buckets are never emitted.
- M1 is never inferred from M5; `aggregate_m5(..., "M1")` is refused.

Committed summary: `BA601_RECONCILIATION_MANIFEST_SUMMARY.json`.
Operator-local full receipt and ledger (outside Git):
`data\ba601_reconciliation_receipt.json` and
`data\ba601_conflict_ledger.json`.

### Materialized aggregates (dry-run from the two reconciled archives)

| Timeframe | Emitted bars | Incomplete buckets skipped | Expected open slots | Missing expected slots | Coverage ratio |
|---|---:|---:|---:|---:|---:|
| M5 canonical | 69,908 | — | 70,367 | 459 | 0.993477 |
| H1 | 5,662 | 199 | 5,863 | 201 | 0.965717 |
| H4 | 1,476 | 108 | 1,584 | 108 | 0.931818 |
| D1 | 242 | 67 | 306 | 64 | 0.790850 |

The 459 missing M5 expected slots include natural archive gaps (for example
Friday 16:55 NY) and the 339 quarantined conflicts. H1/H4/D1 counts reflect
only complete buckets; no silent fill is performed.

## Phase 2 — Reproduced sequence defects and corrections

The supplied `reproduce_ba60.py` was not on disk. An independent reproducible
reproducer was added at `scripts/ba601_reproduce_defects.py`; pre-fix output is
in `data\ba601_reproducer_before.json` and post-fix output in
`data\ba601_reproducer_after.json` (both outside Git).

| Defect | Before | After |
|---|---|---|
| A: L1 H1 rekey reports `CONFIRMED` while `M5 RE-ENTRY` required | `defect_a_present: true`; rekey `CONFIRMED`, source `L1` | `defect_a_present: false`; state `DEVELOPING`, structural `STRUCTURAL_CONFIRMED`, required confirmation `M5`, confirmation `NOT_OBSERVED`, entry `NOT_ELIGIBLE` |
| B: prior H1 close satisfies recovery after a later revisit | `defect_b_present: true`; reload triggered | `defect_b_present: false`; visited true, reload not triggered, state `DEVELOPING` source `L3.SEED_BREAK` |

### Six separated concepts (Defect A)

L1 and L3 rekey output now exposes separately:

1. `structural_setup_recognition` (setup, action, pattern candle timestamp/OHLC)
2. `structural_rekey_status` (`STRUCTURAL_CONFIRMED`, `DEVELOPING`, ...)
3. `required_confirmation_timeframe` (`M5` for L1 rekey/M5 RE-ENTRY; `H1` for seed/M1 structural states)
4. `observed_confirmation_evidence` (status, observed flag, reason, rule status, latest completed M5 candle, M5 observations after pattern)
5. `entry_eligibility` (always `NOT_ELIGIBLE` for the frozen interface; reason included)
6. `invalidation` (price/status/rule)

The frozen Pine names `M5 RE-ENTRY` but provides no numerical M5 confirmation
predicate. No predicate was invented. An H1 pattern is never reported as M5
confirmation. `L3.SEED_RELOAD` remains `CONFIRMED` as an H1-observed structural
state, with `NOT_ELIGIBLE` entry eligibility.

Chart, Intelligence, Models and Historical Ask all read these same fields from
the shared cutoff/provider structure result. Ask answers include the six
concepts and candle evidence; the frontend renders them in the L1/L3 panels.

### Defect B chronology and frozen-source discrepancy

Chronological policy implemented in Python (`gold_structure.py`): each seed
event is evaluated on completed H1 bars with its own candle open/close and
timestamp:

1. `SEED_ESTABLISHED` (D1–D3 complete seed window)
2. `DIRECTIONAL_BREAK` (completed H1 close beyond seed directional edge)
3. `RELOAD_REVISIT` (strictly later candle touches the 25–50% region)
4. `RELOAD_RECOVERY` / `RELOAD_COMPLETED` (same revisit candle or later completed close beyond 25% in seed direction)
5. `BREAK_INVALIDATED` (close beyond 50% before a revisit) or `RELOAD_INVALIDATED` (close beyond 68% after a revisit before recovery)

An earlier close (including the break close) can never satisfy recovery after
a later revisit. Same-bar revisit+recovery is allowed and explicitly flagged
with `same_bar_as_revisit=true`.

**Frozen source behavior (preserved unchanged):**
`corpus/indicators/xau/CEREBUS_XAU_L1_L2_L3_FINAL_V1.pine` lines 631–641
compute `visited` from the current bar `low/high` and `recovered25` from
`h1Close[1]` in the same `newH1` block. After a break, the next H1 evaluation
can therefore use the *previous* H1 close (the break close) as recovery while
the revisit is detected on the new bar. The same block also marks
`seedReloadVisited` on non-`newH1` bars. In addition, lines 521–527 update the
D1–D3 seed range on every month-position-1 bar whenever `qTradeDay` is 1–3,
including Sunday-evening bars after the last counted weekday; the Pine day
counter increments only on weekdays.

**Research intent:** `CEREBUS_XAU_FINAL_MODEL_FREEZE_V1.md` §3.2 requires a
qualifying revisit followed by H1 recovery through the 25% node; recovery is
not satisfied by an earlier close.

**Proposed amendment (not applied to frozen source):**
Amend the frozen Pine so (a) seed accumulation is gated to bars whose NY date
is one of the counted first three weekday dates, and (b) break, revisit and
recovery are evaluated only on completed H1 bars with separate state variables:
record break candle time/close, require revisit candle time > break candle time,
and require recovery candle time >= revisit candle time with that candle's
close beyond 25%. Preserve the original file until the amendment is ratified;
source parity for the old Pine bug is deliberately not retained in Python.

Python-vs-frozen parity: all constants, level arithmetic, tiers and windows
remain in parity (existing BA-60 P1–P10 parity tests pass); the chronological
event ordering is an intentional documented correction to the frozen Pine
ordering above, not a new threshold.

## Phase 3 — Real M5 activation

- L1 Asian range uses completed verified M5 bars for 19:00–03:00
  America/New_York when the selected provider has them; otherwise the H1 path
  remains explicit (`source_timeframe: "H1"`).
- Final M5 candle is the 02:55 NY open (winter `-05:00`, summer `-04:00`),
  closing 03:00 NY. Session completeness checks all expected M5 slots (96 on a
  full session); missing/quarantined slots yield `INCOMPLETE` with
  `ASIAN_SESSION_M5_INCOMPLETE` and a missing-window entry carrying
  `source_timeframe: "M5"`.
- `m5_evidence` reports availability, completed bar count, first/last completed
  M5 candle, final Asian candle, and confirmation rule status.
- Structural Fibonacci/seed levels, M1 levels and quarter projections remain
  existing canonical calculations; quarter-zone mapping is still
  `UNAVAILABLE` with `CANONICAL_QUARTER_MAPPING_UNAVAILABLE` (no mapping or
  statistical rule invented).
- Monday London Range remains `UNAVAILABLE` (GAP-2); Monday Range is never
  substituted.
- Historical governed model snapshots are produced by
  `scripts/ba601_publish_historical_snapshots.py` from verified M5 observations
  at 08:05 NY weekday cutoffs using `XauGameMaterializer`, published into the
  durable snapshot store with configurable retention
  (`CEREBUS_SNAPSHOT_MAX_HISTORY`, default 32; staging uses 512). No snapshot is
  invented where observations are insufficient.

## Phase 4 — Operator experience

- Chart timeframe selector adds `M5` alongside `M1`/`H1`/`D1` (M1 remains
  unsupported for MT5 and is never manufactured).
- Shared replay bar selects provider, exact date/time cutoff and forward/back
  H1 evaluation replay; chart, structure, overlays, models, intelligence and
  Ask use the same provider and cutoff. Model snapshot queries now carry
  `provider` and the models route rejects a provider mismatch.
- L1/L3 panels show structural setup, structural rekey status, required
  confirmation timeframe, observed confirmation evidence, entry eligibility,
  invalidation, source timeframe, final M5 candle, pattern candle, Monday Range
  final candle and seed event chronology with each candle timestamp.
- `DESIGN.md` and the existing terminal structure are preserved.

## Phase 5 — Qualification evidence

(Filled by the staging/browser acceptance section below.)
