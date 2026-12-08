# BA-54 — Canonical CEREBUS Model Materialization & Research Integration

Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`
Required starting HEAD: `b25dba54e2b75515bd59b10ff68714d031816ad5`
Independently verified CI at that HEAD: run `48150868189` (`test` SUCCESS, `postgres` SUCCESS)
Regression baseline at that HEAD: 3,118 passed / 34 skipped / 0 failed

## Overall verdict

**`CANONICAL_INTELLIGENCE_PARTIAL_SOURCE_DEPENDENCIES`**

The application now serves real, source-backed canonical research and a real
materialized CEREBUS model output instead of synthetic placeholders. It cannot
reach `CANONICAL_INTELLIGENCE_CONNECTED` because authorized market data — a
licensed feed and a historical bar archive — is still an operator dependency, and
because SPX/ETHUSD have no source contract in this repository.

## Per-surface verdicts

| | Surface | Verdict |
|---|---|---|
| A | Shared application authentication | **PASS** — one composition, one authority; one session reaches Ask/Markets/Models/Research; revocation closes all four |
| B | Market ingestion composition | **PASS** — explicit `OFFLINE_REPLAY` / `OPERATOR_LIVE` modes; live mode refuses without a present credential; config alone never authorizes a call |
| C | Canonical source inventory | **PASS with named gaps** — 10 evidence cards, 10 claims, 7 model cards, 0 missing sources; SPX/ETHUSD and several §7 mechanisms are named missing sources |
| D | Real research ingestion | **PASS** — 10 cards parsed with digests; 2 cards carry a complete statistic identity; nothing defaulted |
| E | Executable model materialization | **PASS (single model)** — `XAU.GAME.L1_L2_L3.V1@V1` runs through the III.2 → III.3 pipeline; six other families resolve but their measurement bundles are not composed |
| F | Historical replay | **PASS ON FIXTURES / BLOCKED ON REAL DATA** — deterministic replay receipt produced and reproducible; no market-data archive exists to replay |
| G | Models and Research frontend | **PARTIAL** — backend-driven rendering implemented; **not viewed in a browser this session** |
| H | Ask CEREBUS intelligence integration | **PASS (seam) with limitation** — shared snapshot store and provider wired; resolver keys on the single materialized instrument because query plans carry no instrument id |
| I | Browser acceptance | **NOT PERFORMED for BA-54** — no Playwright run; the BA-53 harness still exists and skips without `CEREBUS_DEV_TOKEN` |
| J | Private deployment readiness | **PREPARED, NOT EXECUTED** — migration path documented; no migration applied |

## Evidence index

| Document | Content |
|---|---|
| `SOURCE_INVENTORY.md` | §1 source reconnaissance; what is present and what is a named missing source |
| `CANONICAL_MODEL_REGISTRY.md` | §2 eight registry entries, lifecycle classes 1–8, selection rationale |
| `RESEARCH_INGESTION_CONTRACT.md` | §4 record contract, strict field policy, exact-preservation example |
| `STATISTIC_REGISTRY_STATUS.md` | §4 EV-GATE-09 seam; 2 registered statistics; 8 cards deliberately not registered; gate stays OPEN |
| `CORPUS_COMPOSITION.md` | §5 four corpus modes; no silent fallback, proven |
| `BA53_RECONCILIATION.md` | §3 A–E defects and their corrections with proofs |
| `MATERIALIZED_MODEL_ACCEPTANCE.md` | §6/§8 pipeline, observed output, replay proofs, explicit limitations |
| `HISTORICAL_REPLAY_RECEIPT.json` | §8 machine-readable receipt produced by `scripts/ba54_replay_receipt.py` |
| `MARKET_INTELLIGENCE_INTEGRATION.md` | §9 field-by-field connection of runtime output to the market surface |
| `ASK_INTELLIGENCE_INTEGRATION.md` | §10 shared snapshot identity; supported question classes; limitation |
| `FRONTEND_ACCEPTANCE.md` | §11 Models/Research/Market screens and the verification that was and was not done |
| `PRIVATE_INFERENCE_BOUNDARY.md` | §12 offline provider retained; NVIDIA endpoint synthetic-test-only; private seam prepared |
| `BA55_PERSISTENCE_AND_DEPLOYMENT_HANDOFF.md` | §14 minimum durable persistence and migration path |

## Measured results at this build

```
Full regression         3151 passed / 34 skipped / 0 failed   (baseline 3118 / 34 / 0)
New acceptance tests    35  (tests/test_forge_canonical_model_integration.py)
Canonical evidence      10 cards, 10 claims, 7 model cards, 0 missing sources
Registered models       8 registry entries (7 families + 1 historical generation)
Materializable models   1  (XAU.GAME.L1_L2_L3.V1@V1)
Registered statistics   2  (42/48 = 87.5%, 24/25 = 96.0%), both UNRATIFIED
Corpus mode             CANONICAL_LOCAL_RESEARCH, generation 1, is_synthetic=False
Feed mode               OFFLINE_REPLAY, state CONFIGURED_NOT_QUALIFIED
Replay receipt          f503f45f2c3e0ce35c00e08ce4e45ad4d5657ab3455b3572ef18782674bd92f4
```

## Reproduction

```bash
ENVIRONMENT=dev PYTHONPATH=. python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# startup log prints the local bearer token; open http://127.0.0.1:8000/cerebus

PYTHONPATH=. python scripts/ba54_replay_receipt.py
PYTHONPATH=. python -m pytest tests/test_forge_canonical_model_integration.py -q
PYTHONPATH=. python -m pytest -q
```

## Gates

| Gate | Status |
|---|---|
| EV-GATE-01 | **OPEN** (unchanged by this build) |
| EV-GATE-07 | **OPEN** — licensed-feed qualification and required operational evidence still missing |
| EV-GATE-09 | **OPEN** — statistics are source-backed and identified, but none is ratified |
| BG-C | **BLOCKED** (unchanged) |
