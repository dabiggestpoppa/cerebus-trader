# PRIVATE_INFERENCE_BOUNDARY.md

**BA-54 §12 — Inference path and proprietary-data boundary**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. Current inference provider (unchanged)

The connected application still uses the deterministic offline provider:

```
provider      offline-deterministic
model         deterministic-offline-v1
route         ask-cerebus-offline
mode          deterministic-offline
network       none
```

`app/forge/ask_cerebus/composition.py → _offline_gateway()` builds a
`GatewayService` over `offline_provider_for(package)` with a `SimulatedClock`, a
zero-cost candidate, `local_test_mode=True` and no provider client constructed.

## 2. Can the deterministic provider answer canonical-corpus questions?

Partly, and it says so:

| Question class | Answer path |
|---|---|
| Definitional/model-doctrine questions ("what does rekeying mean", "how does the Asian range establish direction") | The deterministic provider composes prose **only** from the retrieved, already-authorized canonical objects; it cannot add a number that is not in the authorized detail |
| Numeric questions | Answered only when the evidence id is in the packager's authorized statistics table (2 entries at this HEAD); otherwise the existing refusal path applies |
| Current-market questions | Require a materialized snapshot; otherwise `REQUIRED_FIELDS_UNRESOLVED` / `SNAPSHOT_CONTEXT_MISSING` |

No new prose generator was added. The provider was not extended to invent text.

## 3. Proprietary-data boundary (unchanged and strengthened)

* Canonical research is ingested into the **local** persistence port and the
  **local** retrieval index. It is never sent to an external endpoint.
* The NVIDIA free endpoint remains **synthetic-test-only**. It is not constructed
  by this composition and receives no canonical corpus, no model snapshot and no
  provider payload.
* No proprietary document is served raw to a browser: the research surface returns
  typed fields, digests and repository-relative locators to an authorized session,
  and no file content.
* Exposure is enforced: evidence objects are `RESEARCH_LAB`; numeric detail needs
  `evidence.read.research`.

## 4. Private-inference seam (prepared, not activated)

A private provider would be registered through the existing `llm` provider port
(`app/forge/providers/registry.py`) and a `RoutingPolicy` route whose candidates
point at it. Nothing in this build does that.

Constraints that a future private provider must respect:

| Constraint | Status |
|---|---|
| No model download requiring unapproved resources | Honored — nothing downloaded |
| No paid inference | Honored — zero-cost candidate only |
| No external corpus transmission | Honored — corpus stays local |
| No replacement of the selected Nemotron evaluation configuration | Honored — evaluation config untouched |
| No unauthorized live inference | Honored — no live provider constructed |

## 5. Verification

* `test_application_composition_uses_one_authority` — the running composition is
  the offline bundle; `inference_mode == "deterministic-offline"`.
* `test_synthetic_statistics_cannot_masquerade_as_canonical` — the canonical
  corpus and the synthetic table stay disjoint.
* Full regression constructs no network client (no test performs egress).
