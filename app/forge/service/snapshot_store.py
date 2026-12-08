"""One governed snapshot store shared by every serving surface (BA-54 §10).

Ask CEREBUS and the market dashboard must consume *the same* model snapshot
identity.  They cannot do that if each builds its own state, so this module owns
the single store.  The feed writes to it; the market surface and the Ask
snapshot provider both read from it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.forge.service.model_materialization import ModelSnapshot

__all__ = ["GovernedSnapshotStore"]


@dataclass
class GovernedSnapshotStore:
    """Latest materialized snapshot per instrument, plus bounded history."""

    _latest: dict[str, ModelSnapshot] = field(default_factory=dict)
    _history: dict[str, list[ModelSnapshot]] = field(default_factory=dict)
    _by_id: dict[str, ModelSnapshot] = field(default_factory=dict)
    max_history: int = 32

    def publish(self, snapshot: ModelSnapshot) -> ModelSnapshot:
        """Record a snapshot.  The newest cutoff wins; older ones are kept."""

        instrument = snapshot.instrument_id
        current = self._latest.get(instrument)
        if current is None or snapshot.as_of >= current.as_of:
            self._latest[instrument] = snapshot
        history = self._history.setdefault(instrument, [])
        history.append(snapshot)
        if len(history) > self.max_history:
            del history[0 : len(history) - self.max_history]
        self._by_id[snapshot.snapshot_id] = snapshot
        return snapshot

    def latest(self, instrument_id: str) -> ModelSnapshot | None:
        return self._latest.get(instrument_id)

    def by_id(self, snapshot_id: str) -> ModelSnapshot | None:
        return self._by_id.get(snapshot_id)

    def history(self, instrument_id: str) -> tuple[ModelSnapshot, ...]:
        return tuple(self._history.get(instrument_id, ()))

    def instruments(self) -> tuple[str, ...]:
        return tuple(sorted(self._latest))

    def clear(self) -> None:
        self._latest.clear()
        self._history.clear()
        self._by_id.clear()
