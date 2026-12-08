# CORPUS_COMPOSITION.md

**BA-54 §5 — Corpus replacement with explicit modes**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. The defect corrected

The connected application had exactly one corpus: `build_demo_index()` from
`app/forge/ask_cerebus/offline_corpus.py`, plus the module constant
`EVIDENCE_STATISTICS`. Every answer therefore came from synthetic demonstration
fixtures, and nothing prevented a synthetic statistic from being served beside a
canonical model.

## 2. Modes

`app/forge/ask_cerebus/corpus_composition.py` defines four explicit modes:

| Mode | What it composes | Status at this HEAD |
|---|---|---|
| `SYNTHETIC_DEMO` | the BA-51 demonstration fixtures, `is_synthetic = True` | READY (explicitly selected only) |
| `CANONICAL_LOCAL_RESEARCH` | the real `corpus/canonical` artifacts through the same Book I index builder | **READY, generation 1 — the application default** |
| `AUTHORIZED_HISTORICAL_REPLAY` | requires an operator-supplied authorized data source | UNAVAILABLE with a bounded reason |
| `AUTHORIZED_LIVE` | requires an operator-supplied authorized live source | UNAVAILABLE with a bounded reason |

`build_corpus(mode)` returns exactly the requested mode. There is no fallback
branch anywhere in the module.

## 3. No silent fallback, proven

`compose_canonical_corpus()` returns `UNAVAILABLE` and an empty index when:

* the corpus directory is unreadable, or
* it contains no readable record.

In both cases `is_synthetic` is `False`, `generation` is `0`, and
`unavailable_reason` is set. The application then serves honest unavailable
states — it does not answer from synthetic fixtures.

Test evidence:

* `test_canonical_mode_with_no_sources_is_unavailable_not_synthetic`
* `test_authorized_modes_refuse_without_an_authorized_source`

## 4. What canonical mode actually builds

From `corpus/canonical`, one published retrieval generation is compiled:

* **10** `EVIDENCE` objects, `ProductExposure.RESEARCH_LAB`, lifecycle mapped
  from each card's `status:`
* **10** `CLAIM` objects from the claim registry, layer mapped where known
* **7** `MODEL` objects from the model cards, `SUBSCRIBER_MODEL`
* **10** artifacts carrying the real `sha256:` content digest and the
  repository-relative locator
* **10** provenance edges (`artifact SUPPORTS evidence`)

Compiled with `app.forge.retrieval.build_index(gateway, index, IndexBuildMode.APPLY)`.

## 5. Statistics do not cross modes

`DetailAwarePackager` now receives its authorized-statistic table from the
composition:

* canonical mode → `statistics_mapping_for(corpus)` from `StatisticRegistry`
  (2 entries at this HEAD, or an empty mapping)
* synthetic mode → the `EVIDENCE_STATISTICS` demonstration table

A canonical composition with no registered statistic yields an **empty**
mapping, not the synthetic table.

Test evidence: `test_synthetic_statistics_cannot_masquerade_as_canonical`
asserts that the served statistic ids are disjoint from
`EVIDENCE_STATISTICS`, and that the synthetic evidence id
`EV.XAU.SUPPORTED.V1` is absent from the canonical store.

## 6. Entitlement preserved

Retrieval still runs through `ForgePolicyEnforcementService` and the IV.5
validation chain. No proprietary source is transmitted to any external
provider: inference remains the deterministic offline provider (see
`PRIVATE_INFERENCE_BOUNDARY.md`).

## 7. Reproduction

```bash
PYTHONPATH=. python - <<'PY'
from app.forge.ask_cerebus.corpus_composition import build_corpus, CorpusMode
c = build_corpus(CorpusMode.CANONICAL_LOCAL_RESEARCH, repo_root=".")
print(c.status, c.generation, c.is_synthetic)
print(c.statistics.status())
PY
```
