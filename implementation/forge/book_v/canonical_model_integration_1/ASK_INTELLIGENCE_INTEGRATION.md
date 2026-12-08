# ASK_INTELLIGENCE_INTEGRATION.md

**BA-54 §10 — Ask CEREBUS consumes the same model snapshot**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. The defect corrected

The BA-53 Ask composition did not inject the market feed's snapshot state into
its intelligence retrieval service (`AskCerebusRetrievalService` accepts
`snapshot_provider`, but nothing was passed). Ask and the dashboard therefore had
no mechanism to share a model identity — and, after BA-54, they would have drifted
into two competing states.

## 2. The seam implemented

| Piece | Location |
|---|---|
| One snapshot store | `app/forge/service/snapshot_store.py → GovernedSnapshotStore` |
| Published by | the market feed (`_maybe_materialize`) on every successful ingestion |
| Ask-side port implementation | `app/forge/ask_cerebus/retrieval/market_snapshot.py → MaterializedSnapshotProvider` |
| Injected into retrieval | `AskCerebusRetrievalService(index, snapshot_provider=…)` |
| Resolved per request | `AskDependencies.snapshot_context_factory` → `provider.context_for(None)` |

`MarketSnapshotProviderPort.read()` returns an `IntelligenceRef` whose
`snapshot_id` and `snapshot_hash` are the materialized snapshot's
`snapshot_id` and `snapshot_digest`. No second model state exists anywhere.

## 3. Refusal behavior (unchanged, and desired)

When no snapshot is materialized:

* `context_for()` returns `None`
* the application passes `snapshot_context=None`
* `route_intelligence()` returns `REQUIRED_FIELDS_UNRESOLVED` /
  `SNAPSHOT_CONTEXT_MISSING` (or, with a context but
  `provider_configured=False`, `PROVIDER_NOT_CONFIGURED` /
  `MARKET_DATA_NOT_CONFIGURED`)

A current-market question therefore cannot produce current intelligence from
market data alone.

## 4. Proof

* `test_ask_intelligence_route_resolves_the_shared_snapshot` — after ingesting
  canonical bars, the router's ref carries the **same** `snapshot_id`,
  `snapshot_digest` and `model_id` as `composition.snapshots.latest("XAUUSD")`
  and as the HTTP market view.
* `test_ask_intelligence_route_refuses_without_a_snapshot` — with an empty store
  the router returns a refusal, not an answer.
* `test_ask_snapshot_provider_shares_the_market_snapshot` — the HTTP view's
  `model_snapshot.snapshot_id` equals the provider's context identity.

## 5. Supported reference questions

| Question shape | What the build can produce |
|---|---|
| "What does rekeying mean?" | Canonical vocabulary answer from the ingestion of `corpus/canonical` — no numeric claim |
| "How does the Asian range model establish direction?" | Model-doctrine answer citing the XAU model card; the measured range direction is served as a measurement |
| "What structural levels are defined by this model?" | Refusal/bounded answer: `COORDINATE_PROJECTION_NOT_APPLIED` |
| "What did the model indicate at this historical checkpoint?" | `HISTORICAL` ref with `HISTORICAL_RETENTION_UNAVAILABLE` (no archive exists) |
| "What research supports this setup?" | Evidence inventory for the model's claims (10 cards, 10 claims) |
| "What is the measured completion rate under the specified condition?" | Only for the 2 cards with a stated denominator: 42/48 = 87.5% and 24/25 = 96.0%, each with population, n and conditioning event, marked `UNRATIFIED` |

## 6. Honest limitation

The snapshot context resolver keys on the single materialized instrument. The
query plan does not carry an instrument identifier at this HEAD, so the resolver
uses the store's default (the only materialized instrument). A multi-instrument
deployment needs an instrument-bearing plan before this seam can route per
instrument. That is recorded as a BA-55 item, not hidden.
