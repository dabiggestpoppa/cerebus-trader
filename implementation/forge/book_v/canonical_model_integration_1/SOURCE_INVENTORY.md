# SOURCE_INVENTORY.md

**BA-54 §1 — Source reconnaissance and inventory**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`
Required starting HEAD: `b25dba54e2b75515bd59b10ff68714d031816ad5`

## 1. Method

Every source in this inventory was read from this repository at the build HEAD.
No material was assumed from another repository, a local drive or an external
conversation library. A source that is not on disk is recorded as a **named
missing source**, never approximated.

Loader: `app/forge/research/canonical_research.py → load_canonical_research()`.

## 2. What is present

| Kind | Path | Count | State |
|---|---|---|---|
| Evidence cards | `corpus/canonical/evidence/*.md` | 10 | READ, parsed |
| Model cards | `corpus/canonical/models/*.md` | 7 | READ, parsed |
| Claim registry | `corpus/canonical/CLAIM_REGISTRY_V1.md` | 10 rows | READ, parsed |
| Setup operator cards | `corpus/canonical/setups/` | 3 | present, not ingested |
| Card schemas | `corpus/canonical/schemas/` | 3 | present, not ingested |
| Taxonomy / ontology | `corpus/canonical/CEREBUS_CANONICAL_TAXONOMY_V1.md`, `ONTOLOGY_CROSSWALK_V1.md` | 2 | present, not ingested |
| Pricing of sources | `corpus/registry/master_source_index_v1.json`, `RELEASE_MANIFEST_V1.json` | 2 | present, not ingested |
| Pine implementations | `corpus/indicators/**/*.pine` | 8 | present, read-only |
| Model freeze documents | `corpus/models/xau/`, `corpus/models/eur/` | 2 | present, read-only |
| Research reports | `corpus/research/**` | 13 | present, not ingested |
| Raw results | `corpus/results/hypergraph/*.csv` | 2 | present, not ingested |

`load_canonical_research(".")` reports `missing_sources == ()` at this HEAD.

## 3. Evidence cards present (all 10)

| Evidence id | Instrument | sample_n stated | result stated |
|---|---|---|---|
| `EV.EUR.DAILY.PHASE1_TIERS.V1` | EURUSD | 995 | no numeric result line |
| `EV.EUR.HO.D3_DIRECTION.V1` | EURUSD | not stated | 69.5% |
| `EV.EUR.HO.M1_RANGE_CORR.V1` | EURUSD | not stated | no numeric result line |
| `EV.EUR.HO.UNFINISHED_M3.V1` | EURUSD | not stated | 81.0% |
| `EV.EUR.DAILY.NEWS_AUC.V1` | EURUSD | not stated | no numeric result line |
| `EV.EUR.WEEKLY.TIER_RANGE.V1` | EURUSD | not stated | no numeric result line |
| `EV.FIB.R11.ANCHOR_OVERGEN.V1` | EURUSD, XAUUSD, BTCUSD | not stated | no numeric result line |
| `EV.JPY.CARRY.BASKET_RELATION.V1` | USDJPY, AUDJPY, EURJPY | 182 | no numeric result line |
| `EV.XAU.PROMOTION.120_132.V1` | XAUUSD | 25 | 24/25 = 96.0% |
| `EV.XAU.PROMOTION.68_80.V1` | XAUUSD | 48 | 42/48 = 87.5% |

## 4. What is NOT present (named dependencies)

These are required by BA-54 §7 in principle and are **absent from this
repository**. They are not substituted.

| Missing source | Required for | Status |
|---|---|---|
| Asian/London range specification as a standalone canonical model card per instrument | §7 daily range framework for SPX/ETHUSD | MISSING |
| Monthly first-three-day range research | §7 monthly first-three-day range | MISSING |
| Per-instrument session calendars (`SessionRegistry` definitions for the materialized family) | §3E canonical session membership | MISSING |
| Calibration tables for coordinate projection (quarter zones, Fibonacci ladder) | §7 structural levels | MISSING as runtime input; the model card names coordinates but the projection table is not ingested |
| Licensed provider credentials and symbol/licence confirmation for SPX and ETHUSD | §3C registrations, live qualification | MISSING (operator dependency) |
| Historical bar archives for XAUUSD (or any instrument) | §8 real historical replay | MISSING — only the deterministic replay series exists |
| Research study periods and data cutoffs | §4 study-period / data-cutoff metadata | NOT STATED by any of the 10 evidence cards |

## 5. Separation preserved

`corpus/canonical` is read **read-only**. This build writes no file under
`corpus/`. Every record keeps the identity of the file it came from:
repository-relative path plus `sha256:` content digest.
