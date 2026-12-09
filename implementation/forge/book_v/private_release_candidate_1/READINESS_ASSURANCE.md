# Readiness assurance

## Contract

`AppComposition.readiness()` reports the actual state of each dependency; no
dependency is called ready without proof. A nonempty string such as
`NOT_CONFIGURED` must **not** imply readiness. The overall status is `READY`
only when every **required** dependency is ready.

## Fields reported

| Dependency | Meaning | Ready when |
|---|---|---|
| persistence | Database reachable + schema compatible | `database.status == "READY"` |
| authentication | Auth service operational | persistence ready (fails closed otherwise) |
| corpus | Canonical corpus published | `corpus.status == "READY"` |
| market_data | Market feed observed state | observed `feed.readiness().status` (required=False) |
| snapshots | Snapshot storage operational | `snapshots_durable` (verified via `verify_ready()`) |
| observations | Observation storage operational | `observations_durable` |
| inference | Inference mode | `DETERMINISTIC_LOCAL`; `external_network_permitted: false` |

## Corrections made

* Snapshots: previously `"READY" if self.feed.readiness()["status"]` — a
  nonempty status string (e.g. `CONFIGURED_NOT_QUALIFIED`) is truthy, so it
  always reported `READY`. Now `"READY" if self.snapshots_durable`, where
  `snapshots_durable` is true only after `SqlGovernedSnapshotStore.verify_ready()`
  succeeded.
* Observations: previously `"READY" if self.observations is not None` — object
  presence is not proof. Now `"READY" if self.observations_durable`.
* `source` reports the real engine (`sqlite` or `postgresql`), never guessed.
* `market_data` added as a disclosed, `required=False` dependency so an
  unqualified live feed is never mislabeled as READY or as an application crash.
* `NOT_CONFIGURED` / `NOT_APPLICABLE` / `NOT_IMPLEMENTED` used for future
  dependencies; never `HEALTHY`, never `required=True` unless actually wired.

## Container health

The container health check hits
`/forge/v1/application/readiness` and fails (exit 1) unless the required
private-staging dependencies report READY. Missing optional market-data access
is `required=False` and does not fail the health check.

## Verified locally

`TestStartupAndReadiness` and `test_readiness_reports_each_dependency_and_never_a_secret`
pass: persistence READY/durable, authentication source `sqlite`, corpus READY,
snapshots durable, observations durable, inference `DETERMINISTIC_LOCAL`, no
credentials leaked in `/ready` or `/meta`.
