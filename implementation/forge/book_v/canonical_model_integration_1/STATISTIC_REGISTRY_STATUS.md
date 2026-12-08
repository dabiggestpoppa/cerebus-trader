# STATISTIC_REGISTRY_STATUS.md

**BA-54 §4 — Statistic registry seam (EV-GATE-09)**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. Gate status

**EV-GATE-09 remains OPEN.**

The registry is implemented as a seam and is exercised, but it does **not**
claim ratification. Every entry is `UNRATIFIED`. Ratification is an owner
decision, not a build outcome.

## 2. Why a registry at all

A statistic is not a number. It is a number plus the identity that makes the
number mean something. `StatisticIdentity` makes that identity a required
constructor argument:

```
population · sample_size · conditioning_event · target_definition · measure · units
```

A bare percentage cannot be represented: `StatisticIdentity.__post_init__`
refuses an empty field, a non-positive sample size, an unregistered measure, or
units that the measure does not admit.

Admitted measure/unit pairs at this HEAD:

| measure | units |
|---|---|
| `CONDITIONAL_COMPLETION` | `RATIO` |
| `AUC` | `RATIO` |
| `CORRELATION` | `RATIO` |

## 3. Registered statistics at this HEAD (2)

Both come from source cards that state a fraction.

| evidence_id | value | population | n | measure | units | ratification |
|---|---|---|---|---|---|---|
| `EV.XAU.PROMOTION.68_80.V1` | 42/48 = 87.5% | XAUUSD | 48 | CONDITIONAL_COMPLETION | RATIO | UNRATIFIED |
| `EV.XAU.PROMOTION.120_132.V1` | 24/25 = 96.0% | XAUUSD | 25 | CONDITIONAL_COMPLETION | RATIO | UNRATIFIED |

Conditioning events are the cards' verbatim `## Exact claim` sentences; target
definitions are the card titles. Both are source text.

`EV.XAU.PROMOTION.120_132.V1` additionally carries the source's own small-N
standing (`RESEARCH_FLAG_SMALL_N`, N=25); the runtime preserves that flag as a
`SMALL_N_RESEARCH_FLAG` warning rather than upgrading it.

## 4. Statistics deliberately NOT registered (8 cards)

The remaining eight cards state no fraction, or state a percentage without a
denominator, or state no population. They are **not** registered, and the
surface reports them as incomplete rather than filling the gaps:

| evidence_id | why not registered |
|---|---|
| `EV.EUR.HO.D3_DIRECTION.V1` | 69.5% with no stated denominator or sample size |
| `EV.EUR.HO.UNFINISHED_M3.V1` | 81.0% with no stated denominator or sample size |
| `EV.EUR.HO.M1_RANGE_CORR.V1` | no numeric result stated |
| `EV.EUR.DAILY.PHASE1_TIERS.V1` | `sample_n` 995 stated, no fraction and no denominator |
| `EV.EUR.DAILY.NEWS_AUC.V1` | no numeric result stated (candidate) |
| `EV.EUR.WEEKLY.TIER_RANGE.V1` | no numeric result stated |
| `EV.FIB.R11.ANCHOR_OVERGEN.V1` | negative evidence, no fraction |
| `EV.JPY.CARRY.BASKET_RELATION.V1` | `sample_n` 182 stated, no fraction |

This is the required behaviour: a percentage is not served until its
conditioning population and denominator are stated by the source.

## 5. Surface

`GET /forge/v1/research/statistics` (authenticated, `evidence.read.research`):

```json
{
  "outcome": "OK",
  "gate": "EV-GATE-09",
  "status": "UNRATIFIED",
  "registered": 2,
  "ratified": 0,
  "count": 2,
  "statistics": [ { "evidence_id": "...", "statistic": {...}, ... } ]
}
```

## 6. To close EV-GATE-09

1. Owner ratifies a specific statistic identity (population, n, conditioning
   event, target definition, measure).
2. `StatisticRatification.RATIFIED` is recorded for that evidence id.
3. The registry `status()` then reports `RATIFIED` and cites the owner decision.

No step of that is performed by this build.
