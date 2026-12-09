# Admissibility axes (§8)

A snapshot can be perfectly valid and still not answer the question that was
asked. Two independent properties replace the single "has a snapshot" test.

## Axis 1 — provenance

`data/snapshot.provenance_class` is one of:

| Value | Meaning |
|---|---|
| `FIXTURE_REPLAY` | produced from the deterministic fixture series |
| `SYNTHETIC_FIXTURE` | produced from an explicitly synthetic series |
| `QUALIFIED_LIVE` | produced from an authorized, qualified live source |

`provenance_class_for(...)` derives the class from the feed that produced the
input. It is stored with the snapshot, so the label cannot be lost by a later
read.

## Axis 2 — currency

`SnapshotContext.current_admissible` answers one question: may this context answer
a *current-market* request? It is true only for a snapshot whose provenance is
`QUALIFIED_LIVE` and whose data is not stale for the request. A fixture replay is
admissible as a replay, a historical view or an analysis view; it is never a
current-market observation.

## The rule

`route_intelligence` applies the axes separately:

| Request | Fixture snapshot | Live snapshot |
|---|---|---|
| `SnapshotRequest` (current) | refusal `CURRENT_MARKET_NOT_ADMISSIBLE` | answered |
| `HistoricalRequest` | answered, labelled with its provenance | answered |
| no request entity | replay/analysis view, provenance shown | answered |

A valid runtime output never converts a fixture into a current observation. That
was the defect: the old code treated "the model produced an output" as sufficient.

## Where it is visible

* The Ask answer carries the refusal code and the limitation
  `CURRENT_MARKET_NOT_ADMISSIBLE`, so the operator reads why nothing was answered.
* `MarketDataFeed.admissibility()` reports, per instrument, whether a current
  answer is possible and why not. `market_snapshot.admissibility_map()` exposes
  that to the presentation layer.
* The Markets screen states live unavailability for six instruments instead of
  drawing a fabricated price.

## Proof

Rehearsal and tests assert the refusal for a current request over a fixture
snapshot, the answer for the same snapshot as history, and that no path returns a
fixture as current. The browser check
`live-market unavailability is stated, not fabricated` passes with six stated
instruments.
