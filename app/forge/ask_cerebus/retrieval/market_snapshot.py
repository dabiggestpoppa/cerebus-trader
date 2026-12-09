"""Ask-side provider for the governed model snapshot (BA-54 §10, BA-55 §7).

Ask CEREBUS and the market dashboard must answer from **one** model snapshot
identity.  This adapter implements the existing ``SnapshotProviderPort`` seam
over the same governed snapshot store the market feed publishes to, so there is
no second, competing model state.

BA-55 corrections:

* **historical requests resolve the requested checkpoint.**  The BA-54
  implementation read ``store.latest(context.instrument_id)`` for every request,
  which answered a historical question with the newest state.  A request now
  names its instrument, model, version, layer and cutoff and is resolved through
  the store's explicit ``resolve()``.  A missing checkpoint is a governed
  refusal, never a substitution.
* **no first-instrument fallback.**  The instrument comes from the query plan
  (its ``market`` identity) or from an explicit argument.  An unnamed instrument
  produces a refusal instead of silently answering for XAUUSD.
* **instrument mismatch refuses.**  A snapshot that belongs to another
  instrument is never served.
* **current-data admissibility.**  A fixture or synthetic snapshot can describe a
  recorded/historical state, but it cannot satisfy a real current-market request
  just because it produced a valid runtime output.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.forge.ask_cerebus.interpreter.enums import EntityKind
from app.forge.ask_cerebus.retrieval.intelligence import (
    SnapshotContext,
    SnapshotProviderPort,
)
from app.forge.ask_cerebus.retrieval.refs import IntelligenceRef
from app.forge.model_runtime.contract import Layer
from app.forge.service.model_materialization import (
    PROVENANCE_QUALIFIED_LIVE,
    ModelSnapshot,
)
from app.forge.service.snapshot_store import (
    RESOLUTION_FUTURE_SNAPSHOT,
    RESOLUTION_HISTORICAL_UNAVAILABLE,
    RESOLUTION_INSTRUMENT_MISMATCH,
    RESOLUTION_LAYER_MISMATCH,
    RESOLUTION_MODEL_MISMATCH,
    RESOLUTION_MODEL_VERSION_MISMATCH,
    RESOLUTION_NO_SNAPSHOT_FOR_INSTRUMENT,
    RESOLUTION_UNKNOWN_SNAPSHOT_ID,
)

__all__ = [
    "MaterializedSnapshotProvider",
    "Layer",
    "instrument_from_plan",
    "REFUSAL_FOR_RESOLUTION",
]

#: Resolution identity -> bounded refusal code surfaced to the router.
REFUSAL_FOR_RESOLUTION: dict[str, str] = {
    RESOLUTION_NO_SNAPSHOT_FOR_INSTRUMENT: "MODEL_NOT_MATERIALIZED",
    RESOLUTION_UNKNOWN_SNAPSHOT_ID: "SNAPSHOT_NOT_FOUND",
    RESOLUTION_INSTRUMENT_MISMATCH: "INSTRUMENT_MISMATCH",
    RESOLUTION_MODEL_MISMATCH: "MODEL_NOT_MATERIALIZED",
    RESOLUTION_MODEL_VERSION_MISMATCH: "MODEL_VERSION_MISMATCH",
    RESOLUTION_LAYER_MISMATCH: "LAYER_NOT_AVAILABLE",
    RESOLUTION_FUTURE_SNAPSHOT: "CURRENT_DATA_UNAVAILABLE",
    RESOLUTION_HISTORICAL_UNAVAILABLE: "HISTORICAL_SNAPSHOT_UNAVAILABLE",
}

#: Refusal used when a fixture/synthetic state is asked to answer as current.
REFUSAL_CURRENT_NOT_ADMISSIBLE = "CURRENT_MARKET_NOT_ADMISSIBLE"


def instrument_from_plan(plan: Any) -> str | None:
    """The instrument a query plan names, or ``None``.

    The plan already carries the instrument identity (``market``) and typed
    instrument entities; this helper reads it without changing the frozen plan
    contract or its identity hash.  There is no fallback to another instrument.
    """

    market = getattr(plan, "market", None)
    if market:
        return str(market)
    for entity in getattr(plan, "entities", ()) or ():
        if getattr(entity, "kind", None) is EntityKind.INSTRUMENT:
            canonical = getattr(entity, "canonical_id", None)
            if canonical:
                return str(canonical)
    return None


def _layer_for(value: str) -> Layer | None:
    try:
        return Layer(value)
    except ValueError:
        return None


def _layer_value(value: Any) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value))


@dataclass
class MaterializedSnapshotProvider(SnapshotProviderPort):
    """Serve current/historical intelligence from the governed snapshots."""

    store: Any
    feed: Any = None

    def default_instrument(self) -> str | None:
        """Deliberately no default: an unnamed instrument is refused."""

        return None

    # -- context -----------------------------------------------------------

    def context_for(
        self,
        instrument_id: str | None = None,
        snapshot_id: str | None = None,
        *,
        plan: Any = None,
        as_of: str | None = None,
        model_id: str | None = None,
        model_version: str | None = None,
        layer: Any = None,
    ) -> SnapshotContext | None:
        """Resolve the snapshot context for one instrument / checkpoint.

        Returns ``None`` when nothing is materialized for the requested
        identity, which the intelligence router turns into a bounded refusal
        rather than a fabricated answer.
        """

        target = instrument_id or instrument_from_plan(plan)
        if target is None and snapshot_id is None:
            return None
        resolution = self.store.resolve(
            instrument_id=target,
            model_id=model_id,
            model_version=model_version,
            layer=_layer_value(layer),
            snapshot_id=snapshot_id,
            as_of=as_of,
            historical=as_of is not None,
        )
        if not resolution.found or resolution.snapshot is None:
            return None
        return self.context_from(resolution.snapshot, feed=self.feed)

    @staticmethod
    def context_from(snapshot: ModelSnapshot, *, feed: Any = None) -> SnapshotContext:
        qualification = _qualification(feed, snapshot.instrument_id)
        synthetic = snapshot.provenance_class != PROVENANCE_QUALIFIED_LIVE
        freshness = str(qualification.get("freshness") or "UNKNOWN")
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
            # A snapshot existing is not proof that a provider is qualified.
            provider_configured=bool(qualification.get("provider_configured", True)),
            quality=snapshot.quality,
            provider_qualified=bool(qualification.get("provider_qualified")),
            observation_current=bool(
                qualification.get("qualified_for_current_intelligence")
            ),
            observation_fresh=freshness == "FRESH",
            snapshot_synthetic=synthetic,
            snapshot_provenance_class=snapshot.provenance_class,
            snapshot_id=snapshot.snapshot_id,
        )

    # -- read --------------------------------------------------------------

    def read(self, request: Any, context: SnapshotContext) -> IntelligenceRef:
        historical = type(request).__name__ == "HistoricalRequest"
        kind = "HISTORICAL" if historical else "CURRENT"
        requested_cutoff = getattr(request, "as_of", None)
        resolution = self.store.resolve(
            instrument_id=getattr(request, "instrument_id", None)
            or context.instrument_id,
            model_id=getattr(request, "model_id", None) or context.model_id,
            model_version=getattr(request, "model_version", None)
            or context.model_version,
            layer=_layer_value(getattr(request, "layer", None)),
            snapshot_id=getattr(request, "snapshot_id", None),
            as_of=requested_cutoff,
            historical=historical,
        )
        if not resolution.found or resolution.snapshot is None:
            return IntelligenceRef(
                request_kind=kind,
                snapshot_id="",
                snapshot_hash="",
                view="UNAVAILABLE",
                quality=context.quality,
                model_id=context.model_id,
                model_version=context.model_version,
                refusal=REFUSAL_FOR_RESOLUTION.get(resolution.code, "SNAPSHOT_UNAVAILABLE"),
                no_go=(),
            )

        snapshot = resolution.snapshot
        if not historical and not context.current_admissible:
            # A recorded or synthetic state is legitimate as a historical or
            # analysis view; it is not a current-market observation.
            return IntelligenceRef(
                request_kind=kind,
                snapshot_id=snapshot.snapshot_id,
                snapshot_hash=snapshot.snapshot_digest,
                view="UNAVAILABLE",
                quality=context.quality,
                model_id=snapshot.model_id,
                model_version=snapshot.model_version,
                refusal=REFUSAL_CURRENT_NOT_ADMISSIBLE,
                no_go=tuple(snapshot.no_go),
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


def _qualification(feed: Any, instrument_id: str) -> dict[str, Any]:
    if feed is None:
        return {}
    resolver = getattr(feed, "admissibility", None)
    if resolver is None:
        return {}
    try:
        return dict(resolver(instrument_id))
    except Exception:  # an unreadable qualification is not an authorization
        return {}
