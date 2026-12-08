"""Ask-side provider for the governed model snapshot (BA-54 §10).

Ask CEREBUS and the market dashboard must answer from **one** model snapshot
identity.  This adapter implements the existing ``SnapshotProviderPort`` seam
over the same ``GovernedSnapshotStore`` the market feed publishes to, so there is
no second, competing model state.

When no materialized snapshot exists for the instrument, the provider refuses
with a bounded code.  It never invents a current view from market data alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.forge.ask_cerebus.retrieval.intelligence import (
    SnapshotContext,
    SnapshotProviderPort,
)
from app.forge.ask_cerebus.retrieval.refs import IntelligenceRef
from app.forge.model_runtime.contract import Layer
from app.forge.service.model_materialization import ModelSnapshot
from app.forge.service.snapshot_store import GovernedSnapshotStore

__all__ = ["MaterializedSnapshotProvider", "Layer"]


def _layer_for(value: str) -> Layer | None:
    try:
        return Layer(value)
    except ValueError:
        return None


@dataclass
class MaterializedSnapshotProvider(SnapshotProviderPort):
    """Serve current/historical intelligence from the materialized snapshots."""

    store: GovernedSnapshotStore

    def default_instrument(self) -> str | None:
        instruments = self.store.instruments()
        return instruments[0] if instruments else None

    def context_for(
        self, instrument_id: str | None = None, snapshot_id: str | None = None
    ) -> SnapshotContext | None:
        """Resolve the snapshot context for one instrument.

        Returns ``None`` when nothing is materialized, which the existing
        intelligence router turns into ``PROVIDER_NOT_CONFIGURED`` rather than
        a fabricated answer.
        """

        snapshot = (
            self.store.by_id(snapshot_id)
            if snapshot_id
            else None
        )
        if snapshot is None:
            target = instrument_id or self.default_instrument()
            if target is None:
                return None
            snapshot = self.store.latest(target)
        if snapshot is None:
            return None
        return self.context_from(snapshot)

    @staticmethod
    def context_from(snapshot: ModelSnapshot) -> SnapshotContext:
        return SnapshotContext(
            instrument_id=snapshot.instrument_id,
            model_id=snapshot.model_id,
            model_version=snapshot.model_version,
            as_of=snapshot.as_of,
            data_cutoff=snapshot.data_cutoff,
            calculation_version=snapshot.model_runtime_version,
            layer=_layer_for(snapshot.layer),
            clock_id=None,
            session_id=None,
            provider_configured=True,
            quality=snapshot.quality,
        )

    def read(self, request: Any, context: SnapshotContext) -> IntelligenceRef:
        snapshot = self.store.latest(context.instrument_id)
        kind = "HISTORICAL" if type(request).__name__ == "HistoricalRequest" else "CURRENT"
        if snapshot is None:
            return IntelligenceRef(
                request_kind=kind,
                snapshot_id="",
                snapshot_hash="",
                view="UNAVAILABLE",
                quality=context.quality,
                model_id=context.model_id,
                model_version=context.model_version,
                refusal="MODEL_NOT_MATERIALIZED",
                no_go=(),
            )
        return IntelligenceRef(
            request_kind=kind,
            snapshot_id=snapshot.snapshot_id,
            snapshot_hash=snapshot.snapshot_digest,
            view=snapshot.model_state,
            quality=snapshot.quality,
            model_id=snapshot.model_id,
            model_version=snapshot.model_version,
            refusal="",
            no_go=tuple(snapshot.no_go),
        )
