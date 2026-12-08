# FRESHNESS_AND_SESSION_ASSURANCE.md

**BA-53 §4 — Freshness Classification and Session Alignment**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`

## 1. Freshness classification

Computed from the last bar close vs the injected clock, timeframe-aware:

| Classification | Condition |
|---|---|
| `FRESH` | Final bar, age ≤ one timeframe |
| `STALE` | Final bar, age > one timeframe |
| `FORMING` | Last bar non-final (trailing/provisional candle) |
| `NO_OBSERVATION` | No bar exists for the instrument |
| `UNKNOWN` | No clock injected |

Never hardcoded; derived from observed backend state.

## 2. Session alignment

Session membership is reported from the declared NY clock via `session_bounds_utc` over `Instrument.supported_clocks`:

- `OPEN` when the clock falls within a declared session bound.
- `CLOSED` otherwise.
- `None` when no clock is injected.

No holiday calendar is invented; no session bounds are fabricated.

## 3. Readiness from observed dependencies

`/forge/v1/markets/readiness` (anonymous) computes overall status from observed instrument states:

- `NOT_CONFIGURED` when no feeds configured.
- `CONFIGURED_NOT_QUALIFIED` when feeds registered but no verified window.
- `READY` when at least one instrument has a successful bounded ingest.
- `PROVIDER_FAILURE` when a provider request failed.
- `UNAVAILABLE` when ingested but no bars returned.

No dependency is claimed healthy unless an observed success exists. The note states: readiness is observed, not inferred; NOT_CONFIGURED until an operator provisions a licensed feed.

## 4. No hardcoded ready states

Replaced BA-52 hardcoded ready states with actual backend dependency observations. Missing measurements remain unavailable.
