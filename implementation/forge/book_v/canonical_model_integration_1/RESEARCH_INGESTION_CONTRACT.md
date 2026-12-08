# RESEARCH_INGESTION_CONTRACT.md

**BA-54 §4 — Governed research ingestion**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. One evidence authority

This build adds **no** second evidence authority. It reuses:

* `app.forge.canonical.EvidenceStatus` / `ProductExposure` / `ObjectType` / `Layer`
* `app.forge.persistence.records.ArtifactRecord` / `CanonicalObjectRecord` /
  `ProvenanceEdgeRecord`
* the Book I retrieval compiler `app.forge.retrieval.build_index`

The ingestion module only *reads* source files and emits typed records. It
writes no corpus file and creates no parallel status vocabulary.

## 2. Record contract

`EvidenceRecord` (`app/forge/research/canonical_research.py`) carries, per card:

| Required field (§4) | Source | If the card does not state it |
|---|---|---|
| Source identity | `source_path` (repo-relative) | always present |
| Source content digest | `content_digest` = `sha256:` of file bytes | always present |
| Research generation | header `source_generation` | `None`, listed in `unavailable_fields` |
| Instrument | header `market` | `None` |
| Model version | resolved from the frozen III.3 registry via the claim | `None` when unresolved |
| Study period | header `study_period` | `None` (never stated by any card at this HEAD) |
| Data cutoff | header `data_cutoff` | `None` (never stated by any card at this HEAD) |
| Population | header `population`, else the card's declared `market` | `None` |
| Sample size | header `sample_n` | `None` |
| Conditioning event | header `conditioning_event`, else the verbatim `## Exact claim` | `None` |
| Numerator / denominator | a literal `a/b` in `## Result` | `None` |
| Statistical measure | `CONDITIONAL_COMPLETION` only when a fraction is stated | `None` |
| Units | `RATIO` only when a fraction is stated | `None` |
| In-sample / out-of-sample | derived from the lifecycle (`FORWARD_OOS`) or header `oos_status` | `UNAVAILABLE` |
| Limitations | the `## Does not support` lines, verbatim | empty |
| Provenance | `path#digest-prefix` plus `population_basis` / `conditioning_basis` | always present |
| Evidence lifecycle status | card `status` mapped into `EvidenceStatus` | `None` for an unmapped spelling |

`unavailable_fields` is a **computed** property, so an incomplete card names its
own gaps. `statistic_complete` is `True` only when nothing is missing.

## 3. What the parser refuses to do

* It never defaults a missing number, period, cutoff or denominator.
* It never turns a percentage into a probability. A stated `87.5%` is served
  as `87.5%` *with* its conditioning event, population, `n` and denominator.
* It never maps an unknown `status:` spelling into a lifecycle bucket
  (`lifecycle is None`).
* It never treats a card title or a document heading as a measured result.

## 4. Observed result at this HEAD

`load_canonical_research(".")`:

* evidence cards read: **10**
* claim registry rows read: **10**
* model cards read: **7**
* model cards resolving to a registered runtime key: **7 of 7**
* missing sources: **none**
* cards with a complete statistic identity: **2** (both XAU promotion cards)

Example of exact preservation — `EV.XAU.PROMOTION.68_80.V1`:

```
numerator   42
denominator 48
reported    87.5%
population  XAUUSD            (basis: card-declared market)
condition   "Under the source definition of a 68-state surviving the8h
             acceptance/age condition,80 completed in42 of48 cases."
            (basis: verbatim ## Exact claim)
measure     CONDITIONAL_COMPLETION
units       RATIO
missing     data_cutoff, study_period
```

The conditioning text is reproduced exactly as the source writes it, including
its spacing, rather than being cleaned into a false readability.

## 5. Exposure

All ingested evidence objects are created with `ProductExposure.RESEARCH_LAB`.
The HTTP detail route returns numbers only to a session holding
`evidence.read.research`; a session without it receives the metadata and an
explicit `detail` message, never a partial numeric payload.

## 6. Reproduction

```bash
python - <<'PY'
from app.forge.research import load_canonical_research
b = load_canonical_research(".")
for r in b.evidence:
    print(r.evidence_id, r.sample_size, r.numerator, r.denominator,
          r.reported_rate, r.unavailable_fields)
PY
```
