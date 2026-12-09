"""One governed snapshot store shared by every serving surface (BA-54 §10, BA-55 §6).

Ask CEREBUS and the market dashboard must consume *the same* model snapshot
identity.  They cannot do that if each builds its own state, so this module owns
the single store contract.  The feed writes to it; the market surface and the Ask
snapshot provider both read from it.

BA-55 changes:

* **Retention is reconciled across every index.**  The BA-54 implementation
  trimmed ``_history`` but left the evicted snapshots reachable through
  ``_by_id``; an apparently expired snapshot could still be served.  Eviction
  now removes the snapshot from *both* indexes and records an expiry tombstone.
* **Publication is idempotent and conflict-checked.**  Re-publishing the same
  ``snapshot_id`` with the same digest is a no-op; the same identity with
  different content raises ``SnapshotIdentityConflict`` instead of silently
  overwriting a published record.
* **Resolution is explicit.**  ``resolve()`` answers a query that names the
  instrument, model, version, layer and cutoff.  It never substitutes "the
  latest snapshot" for an earlier checkpoint, and it never falls back to the
  first materialized instrument.
* **Provenance class is carried.**  A fixture or synthetic snapshot is not
  interchangeable with a qualified live observation.

Two implementations share the same decision function:

* ``GovernedSnapshotStore``           — in-memory (DEVELOPMENT composition).
* ``SqlGovernedSnapshotStore``        — durable (app.forge.service.snapshot_persistence).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Sequence

from app.forge.service.model_materialization import (
    DECLARED_PROVENANCE_CLASSES,
    PROVENANCE_FIXTURE_REPLAY,
    PROVENANCE_QUALIFIED_LIVE,
    PROVENANCE_SYNTHETIC_FIXTURE,
    ModelSnapshot,
    provenance_class_for,
)

__all__ = [
    "GovernedSnapshotStore",
    "SnapshotResolution",
    "SnapshotIdentityConflict",
    "SnapshotStoreUnavailable",
    "PROVENANCE_FIXTURE_REPLAY",
    "PROVENANCE_SYNTHETIC_FIXTURE",
    "PROVENANCE_QUALIFIED_LIVE",
    "DECLARED_PROVENANCE_CLASSES",
    "RESOLUTION_FOUND",
    "RESOLUTION_NO_SNAPSHOT_FOR_INSTRUMENT",
    "RESOLUTION_UNKNOWN_SNAPSHOT_ID",
    "RESOLUTION_INSTRUMENT_MISMATCH",
    "RESOLUTION_MODEL_MISMATCH",
    "RESOLUTION_MODEL_VERSION_MISMATCH",
    "RESOLUTION_LAYER_MISMATCH",
    "RESOLUTION_FUTURE_SNAPSHOT",
    "RESOLUTION_HISTORICAL_UNAVAILABLE",
    "decide_snapshot",
    "provenance_class_for",
]

#: Resolution identities.  Bounded codes; the caller maps them to refusals.
RESOLUTION_FOUND = "FOUND"
RESOLUTION_NO_SNAPSHOT_FOR_INSTRUMENT = "NO_SNAPSHOT_FOR_INSTRUMENT"
RESOLUTION_UNKNOWN_SNAPSHOT_ID = "UNKNOWN_SNAPSHOT_ID"
RESOLUTION_INSTRUMENT_MISMATCH = "INSTRUMENT_MISMATCH"
RESOLUTION_MODEL_MISMATCH = "MODEL_MISMATCH"
RESOLUTION_MODEL_VERSION_MISMATCH = "MODEL_VERSION_MISMATCH"
RESOLUTION_LAYER_MISMATCH = "LAYER_MISMATCH"
RESOLUTION_FUTURE_SNAPSHOT = "FUTURE_SNAPSHOT"
RESOLUTION_HISTORICAL_UNAVAILABLE = "HISTORICAL_UNAVAILABLE"


class SnapshotIdentityConflict(RuntimeError):
    """The same snapshot identity arrived with different content."""

    def __init__(self, snapshot_id: str, existing_digest: str, incoming_digest: str) -> None:
        super().__init__(
            f"snapshot {snapshot_id} already published with a different digest"
        )
        self.snapshot_id = snapshot_id
        self.existing_digest = existing_digest
        self.incoming_digest = incoming_digest


class SnapshotStoreUnavailable(RuntimeError):
    """The durable snapshot store cannot serve reads/writes."""


@dataclass(frozen=True)
class SnapshotResolution:
    """Outcome of an explicit snapshot lookup."""

    snapshot: ModelSnapshot | None
    code: str
    detail: str = ""

    @property
    def found(self) -> bool:
        return self.snapshot is not None and self.code == RESOLUTION_FOUND


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def decide_snapshot(
    candidates: Iterable[ModelSnapshot],
    *,
    instrument_id: str | None,
    model_id: str | None = None,
    model_version: str | None = None,
    layer: str | None = None,
    snapshot_id: str | None = None,
    as_of: str | None = None,
    historical: bool = False,
) -> SnapshotResolution:
    """Decide which snapshot answers a query — deterministically.

    ``candidates`` are the snapshots the store has already selected for the
    requested instrument (a caller may pass the whole store; the identity
    filters below are enforced here as well).

    Order of decisions:

    1. exact ``snapshot_id`` — unknown, mismatched instrument/model/version/
       layer, or a snapshot after the requested cutoff are all refused;
    2. otherwise the newest snapshot at or before ``as_of`` (or the newest
       overall when no cutoff is given), restricted to the requested model,
       version and layer;
    3. a historical request that can only see future snapshots reports
       ``HISTORICAL_UNAVAILABLE`` rather than answering with a later state.
    """

    ordered = sorted(
        (item for item in candidates if isinstance(item, ModelSnapshot)),
        key=lambda item: (_ts(item.as_of) or datetime.min.replace(tzinfo=timezone.utc), item.snapshot_id),
    )
    cutoff = _ts(as_of)

    if snapshot_id:
        match = next((item for item in ordered if item.snapshot_id == snapshot_id), None)
        if match is None:
            return SnapshotResolution(None, RESOLUTION_UNKNOWN_SNAPSHOT_ID, snapshot_id)
        if instrument_id and match.instrument_id != instrument_id:
            return SnapshotResolution(None, RESOLUTION_INSTRUMENT_MISMATCH, match.instrument_id)
        if model_id and match.model_id != model_id:
            return SnapshotResolution(None, RESOLUTION_MODEL_MISMATCH, match.model_id)
        if model_version and match.model_version != model_version:
            return SnapshotResolution(
                None, RESOLUTION_MODEL_VERSION_MISMATCH, match.model_version
            )
        if layer and match.layer != layer:
            return SnapshotResolution(None, RESOLUTION_LAYER_MISMATCH, match.layer)
        if cutoff is not None and (_ts(match.as_of) or cutoff) > cutoff:
            return SnapshotResolution(None, RESOLUTION_FUTURE_SNAPSHOT, match.as_of)
        return SnapshotResolution(match, RESOLUTION_FOUND)

    if instrument_id is None:
        return SnapshotResolution(None, RESOLUTION_NO_SNAPSHOT_FOR_INSTRUMENT, "")

    scoped = [
        item
        for item in ordered
        if item.instrument_id == instrument_id
        and (model_id is None or item.model_id == model_id)
        and (model_version is None or item.model_version == model_version)
        and (layer is None or item.layer == layer)
    ]
    if not scoped:
        # Distinguish "no snapshot at all for this identity" from "there are
        # snapshots, but none before the cutoff and none matching the identity".
        any_for_instrument = any(item.instrument_id == instrument_id for item in ordered)
        if not any_for_instrument:
            return SnapshotResolution(
                None, RESOLUTION_NO_SNAPSHOT_FOR_INSTRUMENT, instrument_id
            )
        if historical and cutoff is not None:
            return SnapshotResolution(
                None, RESOLUTION_HISTORICAL_UNAVAILABLE, instrument_id
            )
        return SnapshotResolution(None, RESOLUTION_MODEL_MISMATCH, instrument_id)

    if cutoff is None:
        return SnapshotResolution(scoped[-1], RESOLUTION_FOUND)

    eligible = [item for item in scoped if (_ts(item.as_of) or cutoff) <= cutoff]
    if eligible:
        return SnapshotResolution(eligible[-1], RESOLUTION_FOUND)
    if historical:
        return SnapshotResolution(None, RESOLUTION_HISTORICAL_UNAVAILABLE, instrument_id)
    return SnapshotResolution(None, RESOLUTION_FUTURE_SNAPSHOT, instrument_id)


@dataclass
class GovernedSnapshotStore:
    """Latest materialized snapshot per instrument, plus bounded history."""

    _latest: dict[str, ModelSnapshot] = field(default_factory=dict)
    _history: dict[str, list[ModelSnapshot]] = field(default_factory=dict)
    _by_id: dict[str, ModelSnapshot] = field(default_factory=dict)
    _expired: set[str] = field(default_factory=set)
    max_history: int = 32

    def publish(self, snapshot: ModelSnapshot) -> ModelSnapshot:
        """Record a snapshot: idempotent by identity, bounded by retention."""

        existing = self._by_id.get(snapshot.snapshot_id)
        if existing is not None:
            if existing.snapshot_digest != snapshot.snapshot_digest:
                raise SnapshotIdentityConflict(
                    snapshot.snapshot_id,
                    existing.snapshot_digest,
                    snapshot.snapshot_digest,
                )
            return existing

        instrument = snapshot.instrument_id
        current = self._latest.get(instrument)
        if current is None or (_ts(snapshot.as_of) or datetime.min.replace(tzinfo=timezone.utc)) >= (
            _ts(current.as_of) or datetime.min.replace(tzinfo=timezone.utc)
        ):
            self._latest[instrument] = snapshot
        history = self._history.setdefault(instrument, [])
        history.append(snapshot)
        if len(history) > self.max_history:
            evicted = history[: len(history) - self.max_history]
            del history[: len(history) - self.max_history]
            # Retention is reconciled across every index: an expired snapshot
            # must not stay reachable through the secondary lookup.
            for item in evicted:
                self._by_id.pop(item.snapshot_id, None)
                self._expired.add(item.snapshot_id)
            if self._latest.get(instrument) in evicted:
                remaining = [
                    item for item in history if item.snapshot_id not in self._expired
                ]
                if remaining:
                    self._latest[instrument] = remaining[-1]
                else:
                    self._latest.pop(instrument, None)
        self._by_id[snapshot.snapshot_id] = snapshot
        self._expired.discard(snapshot.snapshot_id)
        return snapshot

    def latest(self, instrument_id: str) -> ModelSnapshot | None:
        snapshot = self._latest.get(instrument_id)
        if snapshot is not None and snapshot.snapshot_id in self._expired:
            return None
        return snapshot

    def by_id(self, snapshot_id: str) -> ModelSnapshot | None:
        if snapshot_id in self._expired:
            return None
        return self._by_id.get(snapshot_id)

    def history(self, instrument_id: str) -> tuple[ModelSnapshot, ...]:
        return tuple(self._history.get(instrument_id, ()))

    def instruments(self) -> tuple[str, ...]:
        return tuple(sorted(self._latest))

    def resolve(
        self,
        *,
        instrument_id: str | None,
        model_id: str | None = None,
        model_version: str | None = None,
        layer: str | None = None,
        snapshot_id: str | None = None,
        as_of: str | None = None,
        historical: bool = False,
    ) -> SnapshotResolution:
        return decide_snapshot(
            self._by_id.values(),
            instrument_id=instrument_id,
            model_id=model_id,
            model_version=model_version,
            layer=layer,
            snapshot_id=snapshot_id,
            as_of=as_of,
            historical=historical,
        )

    def is_expired(self, snapshot_id: str) -> bool:
        return snapshot_id in self._expired

    def clear(self) -> None:
        self._latest.clear()
        self._history.clear()
        self._by_id.clear()
        self._expired.clear()


def snapshot_sequence(items: Sequence[ModelSnapshot]) -> tuple[str, ...]:
    """Deterministic identity sequence, used by tests and receipts."""

    return tuple(item.snapshot_id for item in items)
