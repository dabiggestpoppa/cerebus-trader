# FRONTEND_ACCEPTANCE.md

**BA-54 §11 — Models, Research and Market screens**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. What changed

The Models and Research screens were static cards with hardcoded strings. They are
now rendered from governed backend responses.

| Screen | Before | After |
|---|---|---|
| Models (`#screen-models`) | 4 hardcoded cards ("Inference mode", "Provider", …) | `#models-body` filled from `GET /forge/v1/models`; each card shows `model_id@version`, layer, scope, lifecycle, runtime availability, materializability, and — when a snapshot exists — `model_state`, as-of, hash and sub-states |
| Research (`#screen-research`) | 4 hardcoded cards ("Presentation depth", …) | `#research-body` filled from `GET /forge/v1/research` + `GET /forge/v1/research/statistics`; each card shows evidence id, title, instrument, lifecycle, OOS status, generation, and the statistic **with its identity** (value, n, population, measure, units, conditioning event, target definition, ratification, gate) |
| Markets (`#screen-markets`) | state, price, provider, freshness, model name | adds `active_model@version`, snapshot `model_state` + sub-states, structural levels (or "none produced"), setup eligibility, limitations, and a qualification block (`provider_qualified`, `live_observation_verified`, `data_available`, `data_source`, `session_basis`) |

The fixture label now reads `SYNTHETIC FIXTURE — never evidence`.

## 2. No fabricated dashboard values

* Every model card field comes from `GET /forge/v1/models`, which reads the frozen
  registry plus the canonical cards.
* Every research field comes from the parsed cards; a missing field shows the
  `unavailable_fields` list rather than a default.
* Every market model field comes from the runtime snapshot.
* A missing or refused request renders an explicit unavailable state
  (`state.modelsError` / `state.researchError`), never a plausible-looking value.

## 3. Chart behavior

The chart previously drew only when `state === "READY"`. Because fixtures can no
longer reach `READY`, it now draws when `qualification.data_available` is true and
the card is labelled as a fixture. The chart is a data view, not a qualification
signal.

## 4. Session behavior

* Login triggers `pollMarkets`, `pollModels`, `pollResearch`.
* Navigating to Models or Research re-polls.
* Logout clears `state.models`, `state.research`, `state.statistics` and the error
  strings, then re-renders both screens from empty state.
* A stale in-flight response cannot repopulate state: every poll checks
  `state.sessionActive` after `await`.

## 5. Verification status — stated plainly

| Check | Status |
|---|---|
| All rendered fields trace to an HTTP endpoint that was asserted to return 200 with the expected payload | **Verified in tests** (`test_models_surface_lists_the_registered_inventory`, `test_models_readiness_reports_the_corpus`, `test_model_detail_returns_source_backed_claims`, `test_source_backed_statistics_keep_their_identity`, `test_research_inventory_is_exposure_gated`) |
| JavaScript syntax and wiring | **Not executed in a browser this session.** No Playwright run was performed for BA-54, so the rendered DOM was not inspected. |
| Visual layout, mobile drawer, chart rendering | **Not viewed this session.** |

The browser acceptance harness from BA-53 (`tests/test_forge_browser_acceptance.py`)
still exists and skips without `CEREBUS_DEV_TOKEN`. It was not extended for the new
screens and was not run for this build. A reviewer should open
`http://127.0.0.1:8000/cerebus`, sign in with the dev bearer token, and check the
Models and Research screens before treating the UI as accepted.
