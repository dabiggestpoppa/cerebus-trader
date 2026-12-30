# BA-60 — Gold Intelligence Correctness and Temporal Qualification

## Delivery identity

| Item | Value |
|---|---|
| Branch | `ba59-gold-intelligence` (PR #16 against `forge`; not merged) |
| Starting SHA | `3558862e319e818bc913caaddf7389ff9d7fae87` |
| Accepted code SHA | `9a9ebbeb430be52abd65880074941d372ad5c140` (this document and screenshots are the following evidence commit) |
| Preserved `origin/forge` | `3d1da48b72e3daa9010d56cd74bdc52a05946ba0` |
| Private staging | WSL2 Ubuntu 24.04, rootless Podman, `http://127.0.0.1:8443` |
| Staging code at acceptance | `9a9ebbeb430be52abd65880074941d372ad5c140` |
| Browser acceptance | 169/169 checks passed, 13 screenshots |

No live inference, paid feed, order execution, new instrument or new speculative
model was activated. Raw market data remains outside Git.

## Phase 1 — Historical data integrity

### Preserved Dukascopy cache and coverage manifest

All decoded Dukascopy partitions remain in the operator-local cache
`C:\Users\wifik\Desktop\larger-lab\data\ba59-dukascopy` (outside Git; raw files
and partition hashes are preserved). The coverage manifest was generated with
`scripts/ba60_coverage_manifest.py`:

- Operator-local manifest: `C:\Users\wifik\Desktop\larger-lab\data\ba60_coverage_manifest.json`
- Manifest contract: `BA60_COVERAGE_MANIFEST_V1`
- Manifest SHA-256: `1853bf8fef2940c258b13e2f7630f9b5f355eb201614dca3a51d4af12f82fa0e`
- Committed summary: `BA60_COVERAGE_MANIFEST_SUMMARY.json`
- Cache manifest: 286 entries (96 `OK`, 188 `FAILED`, 2 `EMPTY`)

| Timeframe | Decoded partitions | Not acquired | Actual bars | Expected open slots | Missing expected slots | Coverage ratio | Unexpected gaps | Expected-closure intervals |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| D1 | 11 | 12 | 3,434 | 6,848 | 3,426 | 0.499708 | 6 | 4 rule groups |
| H1 | 79 | 178 | 38,853 | 97,724 | 58,939 | 0.396883 | 46 | 4 rule groups |
| M1 | 6 | 0 | 6,840 | 6,840 | 0 | 1.000000 | 0 | 4 rule groups |

- Actual ranges: D1 `2004-01-01T00:00:00Z` → `2026-01-01T00:00:00Z`;
  H1 `2010-06-01T00:00:00Z` → `2026-12-01T00:00:00Z`;
  M1 `2026-12-07T00:00:00Z` → `2026-12-11T22:00:00Z`.
- The manifest separates contiguous blocks, unexpected gaps and expected
  weekend/daily-break/holiday closures. H1 recent gaps include 2026-02→03 and
  2025-12; these are exposed as `missing required windows` rather than hidden.
- The PostgreSQL staging observations exactly match decoded counts:
  `dukascopy|D1|3434`, `dukascopy|H1|38853`, `dukascopy|M1|6840`.

### Operator MT5 `XAUUSD.PRO` M5 CSV support

`app/forge/service/gold_history.py` and `scripts/ba60_import_mt5_m5.py`
implement operator-supplied MT5 M5 archive validation, deterministic
aggregation and import:

- validates header/columns/empty rows, CP1252 or UTF-8 source, source identity,
  broker clock convention (broker offset or explicit UTC), malformed/duplicate
  timestamps, OHLC consistency and bar inside expected market closure;
- computes source/dataset SHA-256 hashes and reports duplicate counts before
  import; identical duplicates are deterministically de-duplicated and
  conflicting duplicates are refused;
- aggregates completed M5 buckets deterministically to H1, H4 and D1, with
  incomplete buckets refused/reported; incomplete boundary buckets are never
  silently promoted;
- refuses `--timeframe M1` with `M1_FROM_M5_FORBIDDEN`; no M1 candle is ever
  manufactured from M5;
- supports `--dry-run` validation without writes and explicit PostgreSQL
  persistence with the `dukascopy`/broker provider ID kept distinct.

Refusal codes covered by executable tests include broker clock
required/invalid/underdetermined/mismatch, missing/empty/invalid source,
malformed rows, duplicate source timestamps, misaligned timestamps,
OHLC inconsistency, source bars in a closure, unsupported target and M1
manufacture refusal.

**Limitation:** the operator's 2026 MT5 `XAUUSD.PRO` M5 archives were not
present on disk during BA-60. The importer/validator/aggregator were exercised
with synthetic MT5-format CSV fixtures; no real operator archive was imported.
The staging Gold workspace therefore runs from Dukascopy H1 observations.

Example operator import after placing the archive locally:

```bash
python scripts/ba60_import_mt5_m5.py \
  --csv <XAUUSD.PRO_M5.csv> \
  --source-identity <broker-account-or-archive-id> \
  --source-symbol XAUUSD.PRO \
  --broker-clock-convention <verified-convention> \
  --timeframe H1 \
  --database-url "$CEREBUS_DATABASE_URL" \
  --dry-run
# Then repeat without --dry-run and with --receipt <json> after review.
```

### Provider isolation and persistence

Historical storage, feed, bars and structure routes are provider-scoped.
Multiple providers fail closed with `PROVIDER_SELECTION_REQUIRED` unless one
is requested; a sole provider is auto-selected. Provider-independent queries
never merge Dukascopy, broker and future live observations. Restart
persistence is verified below.

## Phase 2 — Gold calculation parity

### Exact parity matrix

Source basis: frozen Gold model freeze, frozen Pine L1/L2/L3 indicator, canonical
model card and quarter-zone operator card. All calculations use completed
recorded H1 bars in the America/New_York clock; no threshold or trading rule
was added.

| Layer | Calculation | H1 sufficient? | Required window / finality | States and tests |
|---|---|---|---|---|
| L1 | Asian range high/low/mid/size; 32/58/95 absolute tiers; 20-session median relative state; extensions 32/68%; Pine setup/action/invalidation text | Yes (exact intrabar M5 refinement not evaluated) | Session slots 19:00–03:00 NY (8 H1 opens); final only after session end cutoff; 20 immediately preceding expected sessions must be complete and contiguous | `BUILDING` before session end, `INCOMPLETE` for missing session slots or non-contiguous/insufficient 20-session lookback, `LOCKED` otherwise; P4–P10, P17b |
| L2 | Monday Range Sunday 17:00 → Monday 17:00 NY; weekly range tier; weekly consumption vs 26-week normal median; lower/middle/upper third location; Tuesday path at 15:00 NY checkpoint; legacy weekly labels | Yes | Monday Range expected slots complete at exact Monday 17:00 NY cutoff; 26 immediately preceding calendar weeks complete and contiguous for pace; Tuesday checkpoint locks at first completed H1 bar after 15:00 NY | MR `BUILDING` / `INCOMPLETE` / `LOCKED`, no tier until locked; `STALE` in new week with no observations; P11–P16, P17b |
| L2 canonical gap | Monday London Range | Not computed | Canonical gap `GAP-2`; never substituted by Monday Range | Always `UNAVAILABLE` with canonical-gap reason; P12, Ask refusal |
| L3 | D1–D3 quarter seed; D2–D11 quarter prior; full-M1 range/geometry and 25/50/68/80/100/110/120/132/168/-25/-50/-85 levels; quarter projections; H1 acceptance ladder; Seed Break / Seed Reload / rekey | Yes for frozen H1 closes and ranges | Seed requires complete first-month D1–D3 slots; prior requires D2–D11; full M1 requires the complete month; acceptance streaks reset on missing bars; quarter boundary resets state | Seed/m1 `BUILDING` / `INCOMPLETE` / `LOCKED`; rekey `NOT_ACTIVE` / `DEVELOPING` / `CONFIRMED` / `INCOMPLETE`; acceptance promoted states only on ratified H1 streaks; P17–P23 |
| Aggregate | Five-state vocabulary and diagnostics | — | `BUILDING`, `LOCKED`, `STALE`, `INCOMPLETE`, `UNAVAILABLE` plus `missing_required_windows` | P24–P26; provider mixing fails closed; early cutoff returns `NO_COMPLETED_H1_BARS_BY_CUTOFF` |

**H1-only versus M5-required:** H1 is sufficient for all structure, ranges,
tiers, geometry, acceptance counters and rekey detection listed above. M5 is
explicitly required but **not evaluated** from H1 for L1 `M5 RE-ENTRY`
confirmation/intrabar rejection, exact M5 Asian high/low refinement,
quarter-zone 5-minute close confirmation and manual intrabar sequences. These
requirements are returned in `calculation_requirements` and limitations.

### Exact defects corrected

1. Unfinished Asian sessions could be finalized as AVAILABLE. The engine now
   excludes bars closing after the cutoff, reports an in-progress session as
   `BUILDING`, and locks only at the exact session-end cutoff after all expected
   H1 slots for that session (8 opens) complete.
2. Missing bars could permit structurally incomplete sessions to lock. Every
   required window now checks expected slot completeness; missing session bars
   yield `INCOMPLETE` with missing-slot samples and no finalized tier/setup.
3. The 20-session Asian relative lookback and 26-week weekly median could skip
   missing whole sessions/weeks by taking older observations across a coverage
   gap. Both lookbacks now require the immediately preceding contiguous calendar
   sessions/weeks; gaps yield `ASIAN_RELATIVE_LOOKBACK_INCOMPLETE` or
   `WEEKLY_LOOKBACK_INCOMPLETE` and list missing sessions/weeks (P17b).
4. Provider-independent historical queries could mix observations from several
   providers. All historical selection is provider-scoped and fails closed when
   multiple providers exist without a selection; cross-provider mixing fails
   closed (P26, service tests).
5. Required historical windows were not established sufficiently for L1/L2/L3
   seed, prior, full M1, acceptance streaks and Tuesday checkpoints. Required
   window completeness/state metadata is now explicit, aggregation/rekeys/
   invalidations are chronological, and Monday Range finalizes at exact Monday
   17:00 NY while preserving the Monday London Range canonical gap.
6. Replay previously shifted the chart offset without recalculation. A shared
   completed-by-cutoff replay cursor now controls bars, L1/L2/L3, overlays,
   model workspace, intelligence workspace and Ask context, with separate
   panning and Back/Forward/Reset/date controls.
7. Historical Ask lacked offline historical-state answers and fail-closed
   boundaries. Six capabilities, citations, actual values, model alias
   reconciliation and refusals are implemented; Lookback-incomplete L1 answers
   now report the actual observed session and the missing 20-session lookback
   instead of claiming session-bar incompleteness.
8. Visual/UI correctness found in browser acceptance: the previous cutoff's
   crosshair readout stayed visible after replay time changed (now cleared);
   colliding chart level labels are skipped while all lines and table rows
   remain; the structure card now shows the rekey source state; fail-closed
   refusals no longer display an empty observed-state placeholder.

## Phase 3–4 — Replay and Ask CEREBUS

- Default cutoff is the latest recorded close of the selected provider; all
  evaluated bars satisfy `close_time <= cutoff`, both server-side and by a
  frontend guard.
- Date input, Set cutoff, Back, Forward and Latest/Reset act on the shared
  cursor. Dragging/wheeling changes only the viewport offset; Reset pan keeps
  replay time. Panning and replay are labelled separately.
- Historical Ask resolves context from the shared cutoff/provider and answers:
  Asian range, weekly tier, structural levels, satisfied model conditions,
  rekey developing/confirmed, and missing data/evidence. Answers include
  observed-state metadata, cutoff/provider chips, model/data/Pine citations and
  the unratified-statistics notice.
- Unsupported historical statistics (`UNRATIFIED_HISTORICAL_STATISTIC`),
  advice/forecast, Monday London Range canonical gap and unsupported questions
  fail closed with no claims, numbers or citations. All six BA-59 research
  questions remain on the corpus chain.

## Dedicated and regression test results

| Suite | Command / location | Result |
|---|---|---|
| Gold parity | `tests/test_ba60_gold_parity.py` | 30 passed |
| Historical data/import | `tests/test_ba60_gold_history.py` | 9 passed |
| Historical Ask | `tests/test_ba60_gold_ask.py` | 17 passed |
| Shared service/routes | `tests/test_ba60_gold_service.py` | 5 passed |
| Dedicated total | four files above | **61 passed** |
| Full regression | `python -m pytest -q` | **3,278 passed, 40 skipped, 9 warnings** in 165.83 s |
| Real PostgreSQL | `FORGE_TEST_DATABASE_URL` temp DB `forge_ba60_test`, `tests/test_forge_postgres_integration.py` | **19 passed** in 5.49 s; temp DB dropped |

PostgreSQL tests ran against a temporary database in the staging Postgres
container; the production `cerebus` database was not truncated or modified.

### No-lookahead evidence

- `test_ba60_p27_prefix_equivalence_and_modified_future_no_lookahead`: a prefix
  calculation produces identical output when future observations are
  deliberately changed; later cutoffs change only after the changed bar
  closes.
- `test_ba60_p5`–`p8`, `p11`, `p13`, `p14`, `p16`, `p20`, `p22`, `p23`,
  `p24`: unfinished/missing sessions, Monday Range finality, Tuesday checkpoint,
  stale cutoff, missing seed/acceptance/prior windows and state transitions.
- `test_ba60_s2`: a cutoff in the middle of a bar excludes that bar, and the
  cursor references only completed bars.
- Browser acceptance: at `2026-11-30T23:00:00Z` the evaluation bar is
  21:00→22:00Z and Monday Range is LOCKED 23/23 W-T3; Back to
  `2026-11-30T21:00:00Z` recalculates the evaluation bar 20:00→21:00Z, state
  `BUILDING`, Monday Range 22/23 `BUILDING`, tier `null`, and DOM text has no
  later W-T3; Forward to 22:00Z locks 23/23 W-T3; Forward to
  `2026-12-01T00:00:00Z` caps bars at that close; Reset returns to LATEST with
  the crosshair readout cleared. All three scenarios verified visible chart
  bars end at or before the selected cutoff and match the response evaluation
  bar.

## Browser acceptance and screenshots

Run against `http://127.0.0.1:8443` with the rebuilt BA-60 staging app:
`BA60_BROWSER_ACCEPTANCE.json` reports **169 passed, 0 failed** and 13
screenshots in `ba60_screenshots/`.

| Scenario | Cutoff | Actual verified values |
|---|---|---|
| Normal session | `2026-11-30T23:00:00Z` | State `LOCKED`; L1 `LOCKED` 2026-11-30 range 3646.44–3704.34 (mid 3675.39, size 57.90), L1-T2, relative NORMAL 0.89x; L2 `LOCKED` W-T3, Monday Range 3608.44–3704.34 (mid 3656.39, size 95.90, 23/23 slots), pace NORMAL 0.43x vs 26-week median 221.80; L3 `LOCKED` bear seed 122.08 edge 4103.81, bear M1 355.91 high 4225.89 low 3869.98, rekey CONFIRMED source L3.SEED_RELOAD; 38 levels including L3.M1_68=4112.00, L3.M1_50=4047.94, L3.M1_100=4225.89; Ask answers actual ranges/tier/levels/7 satisfied conditions with citations; Intel and Model share cutoff/provider; Back/Forward/Reset checked. |
| Rekey developing | `2026-10-07T23:00:00Z` | State `LOCKED`; L1 `LOCKED` 2026-10-07 range 4126.69–4169.89 (mid 4148.29, size 43.20), L1-T2, NORMAL; L2 `LOCKED` W-T2, Monday Range 4122.97–4170.14 (mid 4146.56, size 47.17, 23/23), Tuesday path `LOCKED` LONG PATH, pace NORMAL; L3 seed BEAR 122.08 edge 4103.81, break triggered, reload not triggered, rekey `DEVELOPING` source `L3.SEED_BREAK`, setup `M1 SEED BREAK` `ACTIVE`, M1 `BUILDING`; 19 levels including L3.SEED_25=4134.33, L3.SEED_50=4164.85; Ask says "DEVELOPING, not confirmed" with source and basis; Intel shows rekey DEVELOPING and seed LOCKED. |
| Incomplete data | `2026-01-15T20:00:00Z` | State `INCOMPLETE`; L1 `INCOMPLETE` reason `ASIAN_RELATIVE_LOOKBACK_INCOMPLETE`, observed range 4580.82–4617.92 (size 37.10, mid 4599.37, tier L1-T2), session slots 8/8, lookback 10/20 sessions, missing samples 2025-12-18 onward; L2 `INCOMPLETE` reason `WEEKLY_LOOKBACK_INCOMPLETE`, Monday Range `LOCKED` 4511.90–4629.98 (mid 4570.94, size 118.08) W-T3, lookback 12/26 complete, pace `INCOMPLETE`; L3 independently `LOCKED`, bull seed 158.66 edge 4468.28, rekey CONFIRMED L3.SEED_RELOAD, setup `M1 SEED RELOAD` `ACTIVE`; 19 levels; Ask reports observed range and missing lookback without finalizing relative state; missing-data Ask names both missing windows, reasons and samples; unsupported statistic fails closed. |

Additional verified browser properties: layer toggles hide only their rendered
level rows (38 → 33 → 26 → 38 away/restored), level rows expose exact prices
and titles, model workspace explicitly reports `HISTORICAL_UNAVAILABLE` when
no governed snapshot matches the cutoff (no silent fallback; expected 404s are
not counted as unexpected failures), six BA-59 research questions remain
ANSWERs with claims/citations, and there are no unexpected console errors or
HTTP failures.

Screenshots:

- `00_latest_baseline.png`
- `01_normal_chart_2026-11-30.png`
- `02_normal_ask_asian_range.png`
- `03_normal_intelligence_shared_context.png`
- `04_normal_model_shared_context.png`
- `05_normal_back_building_21z.png`
- `06_rekey_chart_2026-10-07.png`
- `07_rekey_intelligence_shared_context.png`
- `08_rekey_ask_rekey_state.png`
- `09_incomplete_chart_2026-01-15.png`
- `10_incomplete_ask_asian_range.png`
- `11_incomplete_ask_missing_data.png`
- `12_fail_closed_historical_statistic.png`

## Restart persistence

The staging app container was recreated multiple times (and Postgres was
restarted once during the initial compose recreate) without deleting named
volumes. After the final restart, readiness returned HTTP 200 with
`PRIVATE_STAGING` and durable persistence `READY`; the PostgreSQL observation
counts remained `dukascopy|D1|3434`, `dukascopy|H1|38853`,
`dukascopy|M1|6840`; both containers were healthy. The acceptance operator
credential was written outside the repository and removed from the temporary
location after use; it is not stored in Git or screenshots.

## Remaining limitations

- Operator 2026 MT5 `XAUUSD.PRO` M5 archives are absent; real archive import
  remains an operator step. Importer evidence is fixture-based.
- H1 history has unexpected gaps (notably 2026-02/03 and 2025-12). The
  incomplete scenario intentionally demonstrates INCOMPLETE states and missing
  windows; it does not pretend full coverage.
- M5-required confirmations and Monday London Range (canonical gap GAP-2) are
  not computed; quarter-zone entry confirmation is unavailable.
- No governed model snapshot exists for the Gold model at the tested historical
  cutoffs; the model workspace reports `HISTORICAL_UNAVAILABLE` explicitly and
  shares the historical Gold structure card instead of fabricating a snapshot.
- The Dukascopy cache still has 188 failed and 2 empty manifest entries; the
  full archive was not a blocking requirement.
- Hosted CI and the external Kilo check must be read at the final pushed head;
  Kilo is an external billing/integration check, not a code finding (starting
  SHA Kilo check-run `153620014310` has zero annotations and output "Insufficient credits
  to run review").

## Operator instructions — update the local deployment

Run from WSL Ubuntu-24.04 as user `cerebus` unless noted. Use the final PR #16
branch head, never `forge`. Back up PostgreSQL before a production update if
desired; never use `down -v`.

```bash
# 1. Update the WSL checkout from the local Windows repo (or your Git remote).
cd ~/cerebus-trader
git -c safe.directory=/mnt/c/Users/wifik/Desktop/larger-lab/cerebus-trader/.git \
  fetch origin ba59-gold-intelligence
git reset --hard FETCH_HEAD
git rev-parse HEAD
git status --short        # expect clean

# 2. Rebuild only the application image; preserve all named volumes/data.
export XDG_RUNTIME_DIR=/run/user/1000
C="podman-compose --env-file .env.private-staging -f docker-compose.private-staging.yml"
$C build app

# 3. Recreate only the app container (keeps postgres, pgdata and data volumes).
podman stop -t 5 cerebus-private-staging_app_1
podman rm cerebus-private-staging_app_1
$C up -d --no-deps app

# 4. Verify readiness and persistence.
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness
podman exec cerebus-private-staging_postgres_1 psql -U cerebus -d cerebus -Atc \
  "select provider_id, timeframe, count(*) from forge_market_observations group by 1,2 order by 1,2"
podman ps --format "{{.Names}} {{.Status}}"
```

No new schema migration was added by BA-60; if migrations must be checked
explicitly, run
`$C run --rm migrate python -m app.forge.persistence.sql.migrate --check`
(expected `OK`), and apply with `$C run --rm migrate --apply` only when needed.
Provision a fresh operator credential when required:

```bash
podman exec cerebus-private-staging_app_1 \
  python -m scripts.ba55_provision_operator provision \
  --email <operator-email> --role RESEARCH_ADMIN \
  --label <label> --ttl-minutes 480 \
  --token-out /tmp/cerebus_operator_token
```

Then copy the token out of the container to a local owner-only file, remove
the in-container temporary copy, and sign in at `http://127.0.0.1:8443/cerebus`.
Never put `.env.private-staging` or tokens in Git, logs, screenshots or chat.
