# BA53_RECONCILIATION.md

**BA-54 §3 — Reconciliation of the BA-53 application composition**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

BA-53 shipped a working governed surface. Five integration defects were found by
independent inspection. Each is corrected below with the mechanism and the test
that proves it.

---

## A. Unified authentication and session authority

**Defect.** `_attach_ask_router()` built its own `build_offline_bundle()`; the
mounted market router received `_build_forge_container().authentication`, whose
persistence port is `None`. The Ask development session was therefore not
demonstrably the session the market router accepted, and revocation could not be
shown to invalidate both.

**Correction.** `app/forge/service/app_composition.py → build_app_composition()`
builds **one** `AppComposition` that owns one persistence port, one
`ForgeAuthenticationService`, one corpus/retrieval generation, one feed and one
snapshot store. `app/main.py → _attach_connected_surfaces()` attaches Ask,
Markets, Models and Research over it and records it on `app.state.forge_composition`.

**Proof** (against `app.main:app`, not a separately built router):

* `test_one_session_reaches_every_surface` — one bearer credential returns 200 on
  `/forge/v1/ask/session/verify`, `/forge/v1/markets`, `/forge/v1/models`,
  `/forge/v1/research`.
* `test_revocation_closes_every_surface` — after
  `ForgeAuthenticationService.revoke_all_sessions(principal)`, all four return 401.
* `test_capability_boundary_still_applies` — a `USER` session authenticates and is
  still refused with 403 `CAPABILITY_REQUIRED`.
* `test_application_composition_uses_one_authority` — `composition.authentication
  is composition.ask.authentication` and `composition.store is composition.ask.store`.

No duplicate development identity is issued.

---

## B. Actual market feed composition

**Defect.** `build_market_feed()` returned a coordinator with the registry only.
No provider, no mode, no snapshot store; every instrument reported
`NOT_CONFIGURED` and no model could be materialized.

**Correction.** `build_market_feed()` now composes explicitly:

* `FeedMode.OFFLINE_REPLAY` (default) — registers the in-memory
  `ReplayProvider` (`app/forge/service/replay_feed.py`) for XAUUSD only. It opens
  no socket and reads no credential. Every candle is `SYNTHETIC_FIXTURE`
  provenance.
* `FeedMode.OPERATOR_LIVE` — **refuses** in `build_market_feed`; a live adapter
  can only be registered by `build_operator_live_feed(...)`, which requires both
  an operator-supplied adapter **and** `credentials_present=True`.

Configuration alone therefore never authorizes a network call.

**Proof:** `test_offline_replay_feed_opens_no_provider_and_never_qualifies`,
`test_operator_live_mode_requires_a_present_credential`.

The replay path deliberately reuses the III.1 scripted `fake_alpha` normalization
schema and the real `normalize_feed`, so the offline path exercises the same
normalization, reconciliation and finality code as a live provider would.

---

## C. Instrument registrations

**Defect.** The ingestion registry (EURUSD, XAUUSD, BTCUSD, USDJPY, AUDJPY,
EURJPY) does not register SPX or ETHUSD.

**Correction: not performed, and deliberately so.** Adding them requires a
source contract this repository does not hold:

| Instrument | Missing |
|---|---|
| SPX | cash-index provider symbol, and commercial display/redistribution licence terms |
| ETHUSD | spot venue and exact provider symbol (a perpetual is not a spot substitute) |

Inventing either would be an unauthorized instrument mapping. The honest
resolution is preserved: both report `NOT_CONFIGURED` with a bounded reason, and
`SPY` is **not** substituted for SPX and no perpetual is substituted for ETHUSD.

The one addition made is a **non-vendor** fixture provider mapping
(`FIXTURE_PROVIDERS = ("fake_alpha",)`) in the additive
`app/forge/market_data_ingest/registry.py`. It publishes the canonical
instrument id as its source symbol, so no vendor spelling is claimed and the
vendor table `symbols.py` is left byte-identical.

**Proof:** `test_models_surface_lists_the_registered_inventory` asserts that
`SPX` has no materializable model; the markets surface reports
`NOT_CONFIGURED / instrument_not_registered`.

---

## D. Freshness and provenance

**Defect.** The coordinator set `READY` whenever a non-empty normalized bar
collection existed — synthetic or recorded fixtures included.

**Correction.** `ObservationSource` is now a separate axis
(`SYNTHETIC_FIXTURE`, `RECORDED_REPLAY`, `LIVE_PROVIDER`), and
`_qualify()` applies five independent gates. Qualification requires **all** of:

1. the observation source is `LIVE_PROVIDER`;
2. every bar is `Finality.FINAL`;
3. the quality outcome is not `DEGRADED`;
4. the last bar is not `STALE` and not `FORMING`;
5. not every bar carries `SYNTHETIC_FIXTURE` provenance (anti-contradiction).

`MarketView.qualification` reports the axes separately: `data_available`,
`fixture_available`, `provider_configured`, `provider_qualified`,
`live_observation_verified`, `freshness`, `quality`, `coverage`, `runtime_ready`,
`qualified_for_current_intelligence`.

**Proof:**

* `test_offline_replay_feed_opens_no_provider_and_never_qualifies` — 240 ingested
  bars, `COMPLETE`, `FRESH` … and the state is `CONFIGURED_NOT_QUALIFIED` with
  reason `synthetic_fixture_observations_cannot_qualify`.
* `test_stale_and_future_observations_cannot_qualify`
* `test_readiness_reports_observed_status_after_ingest` (updated BA-53 baseline)
* `test_a_forming_bar_cannot_become_a_final_structural_fact`

---

## E. Structural and session semantics

**Defect 1 — monthly structure read W1.** `market_view()` passed `"W1"` for
`monthly_structure`.

**Correction.** It now reads `"M1"`. Proof:
`test_monthly_structure_reads_the_monthly_timeframe` asserts that an instrument
with no ingested M1 series reports `{"bars": 0, "span": "NO_DATA"}` instead of
being silently answered by the weekly series.

**Defect 2 — session membership from a rolling hour.** `_session_state()` called
`session_bounds_utc(now.date(), now.time(), now.time() + 1h, clock_id)` and
declared `OPEN` whenever the result bracketed *now* — an arbitrary rolling hour,
not a session.

**Correction.** `_session_state()` returns `None` with
`session_basis = "NO_CANONICAL_SESSION_DEFINITION:<clocks>"` unless a frozen
III.1 session definition resolves for the instrument's model. No definition is
registered for the materializable family at this HEAD, so the honest answer is
unresolved. Daylight-saving handling is inherited from the clock identity when a
definition does exist (`session_bounds_utc` converts both edges through the
clock).

**Proof:** `test_session_state_is_not_derived_from_a_rolling_hour`.

---

## Summary

| Item | Status |
|---|---|
| A. Unified authentication | CLOSED — one authority, proven against `app.main:app` |
| B. Market feed composition | CLOSED — explicit modes; live mode refuses without credential |
| C. Instrument registrations | CLOSED AS A BLOCKER — SPX/ETHUSD need an operator source contract; no substitution |
| D. Freshness and provenance | CLOSED — five qualification gates, fixtures can never qualify |
| E. Structural and session semantics | CLOSED — M1 fix; session membership no longer invented |
