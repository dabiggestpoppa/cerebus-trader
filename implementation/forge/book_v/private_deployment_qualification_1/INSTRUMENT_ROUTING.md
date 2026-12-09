# Instrument routing (§7)

## The defect

A query plan carried no instrument id. The Ask snapshot resolver therefore used
the single materialized instrument, and a question about gold could be answered
from whatever snapshot happened to exist. A second instrument would have made the
answer ambiguous.

## The correction

`instrument_from_plan(plan)` reads the instrument from the frozen plan's own
`market` / instrument entity. It adds no field to the plan schema, so no plan id
and no plan digest changes; the frozen interpreter is untouched and its pinned
hash still matches.

The precedence is fixed and one-directional:

1. an instrument named in the plan's market entity;
2. otherwise an instrument declared by an entity that the plan marks as an
   instrument;
3. otherwise **no instrument** — and therefore no snapshot.

Step 3 is the important one. There is no fallback to the first instrument, to the
last used instrument, or to the only materialized instrument.

## Refusals

| Situation | Result |
|---|---|
| plan names XAUUSD, snapshot exists | the snapshot is routed with its id, digest and model id |
| plan names an instrument with no snapshot | refusal, never another instrument's state |
| plan names no instrument | refusal; the router does not guess |
| snapshot belongs to a different instrument | `INSTRUMENT_MISMATCH`, no answer |

`route_intelligence(plan, context, provider)` returns refs, not silence: a
refused route carries a refusal record, so the answer layer can state why.

## Proof

`tests/test_forge_private_staging_durability.py` asserts:

* the routed ref uses the instrument's own `snapshot_id` and digest;
* a request for an absent instrument produces `NO_SNAPSHOT_FOR_INSTRUMENT`;
* a plan without an instrument produces no snapshot context;
* no code path returns the latest snapshot for a historical request.

The last assertion is the direct regression test for the original defect.
