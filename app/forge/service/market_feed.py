"""Governed market-data feed service (BA-53).

Composes the existing Book III ingestion machinery — provider adapters,
canonical normalization, session/clock alignment and the frozen quality
vocabulary — into a bounded, authenticated market-intelligence surface.

No raw provider payloads, credentials, storage paths or secrets ever leave
this module. Bars are served only after canonicalization, so provider
identity travels as provenance on every observation and finality is always
decided by the III.1 observation cutoff, never by the vendor.

The feed is honest by construction: an instrument with no configured
provider reports NOT_CONFIGURED; a configured provider with no verified
window reports CONFIGURED_NOT_QUALIFIED; live data exists only when an
operator provisions credentials and a bounded source request succeeds.
Nothing here fabricates prices, fills gaps, or promotes a forming bar to
final.

This module lives in the service layer (alongside ``market_routes.py`` and
``ask_routes.py``), not in the deterministic ``app.forge.market_data``
kernel, which must remain free of any serving surface and wall-clock use.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Mapping, Sequence

from app.forge.market_data.bars import (
    Bar,
    Finality,
    ProvenanceKind,
    assess_finality,
    finalize_for_cutoff,
    reconcile,
    TIMEFRAME_MINUTES,
)
from app.forge.market_data.errors import ConventionViolationError, UnknownAliasError
from app.forge.market_data.instruments import Instrument, InstrumentRegistry
from app.forge.market_data.quality import DataOutcome, QualityFlag, normalize_flags
from app.forge.market_data.sessions import session_bounds_utc

from app.forge.market_data.errors import UnsupportedTimeframeError
from app.forge.market_data.normalize import (
    FeedResult,
    TimestampStyle,
    normalize_feed,
    provider_schema,
)

from app.forge.service.model_materialization import (
    MATERIALIZABLE_MODELS,
    MaterializationUnavailable,
    ModelSnapshot,
    materializer_for,
)
from app.forge.service.observation_store import ProviderSelectionRequired
from app.forge.service.replay_feed import ReplayProvider, build_replay_provider
from app.forge.service.snapshot_store import GovernedSnapshotStore

__all__ = [
    "MarketState",
    "MarketView",
    "BarSummary",
    "FeedConfig",
    "FeedMode",
    "ObservationSource",
    "MarketDataFeed",
    "build_market_feed",
    "build_operator_live_feed",
]


class FeedMode(str, Enum):
    """How the feed is allowed to obtain bars (BA-54 §3B)."""

    #: Deterministic in-memory replay.  No network, no credential.  Every bar
    #: is SYNTHETIC_FIXTURE provenance, so it can never qualify a live feed.
    OFFLINE_REPLAY = "OFFLINE_REPLAY"
    #: Operator-authorized provider mode.  Requires an explicit composition
    #: plus a present credential; configuration alone never authorizes a call.
    OPERATOR_LIVE = "OPERATOR_LIVE"


class ObservationSource(str, Enum):
    """Where a bar set actually came from (BA-54 §3D).

    Only ``LIVE_PROVIDER`` can satisfy live-feed qualification.  This is a
    separate axis from freshness and quality: a fresh, complete, stale-free
    fixture is still a fixture.
    """

    SYNTHETIC_FIXTURE = "SYNTHETIC_FIXTURE"
    RECORDED_REPLAY = "RECORDED_REPLAY"
    LIVE_PROVIDER = "LIVE_PROVIDER"


class MarketState(str, Enum):
    """Operational state of one instrument's market feed.

    These are serving states, not quality flags. They describe whether the
    application can present an authorized price for an instrument and why
    not when it cannot.
    """

    NOT_CONFIGURED = "NOT_CONFIGURED"
    CONFIGURED_NOT_QUALIFIED = "CONFIGURED_NOT_QUALIFIED"
    READY = "READY"
    DELAYED = "DELAYED"
    STALE = "STALE"
    MARKET_CLOSED = "MARKET_CLOSED"
    PARTIAL_COVERAGE = "PARTIAL_COVERAGE"
    PROVIDER_FAILURE = "PROVIDER_FAILURE"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class BarSummary:
    """Provider-quarantined summary of one canonical bar for consumer use."""

    instrument_id: str
    timeframe: str
    open_time: str
    close_time: str
    open: str
    high: str
    low: str
    close: str
    volume: str | None
    provider: str
    finality: str
    source_timestamp: str
    provenance: str


@dataclass(frozen=True)
class MarketView:
    """Governed market view for one instrument.

    Only fields the connected backend can actually authorize are present.
    A model that is not materialized is reported as such, never invented.
    """

    instrument_id: str
    symbol: str
    asset_class: str
    state: MarketState
    feed_type: str | None
    provider: str | None
    last_price: str | None
    last_observation: str | None
    freshness: str
    session_state: str | None
    daily_structure: dict[str, Any] | None
    weekly_structure: dict[str, Any] | None
    monthly_structure: dict[str, Any] | None
    active_model: str | None
    directional_bias: dict[str, Any] | None
    structural_levels: tuple[dict[str, Any], ...]
    setup_eligibility: str | None
    evidence_available: bool
    data_is_recorded_fixture: bool
    data_is_synthetic: bool
    as_of: str
    # BA-54: separate axes.  Data availability is not qualification.
    data_source: str | None = None
    session_basis: str = "NO_CANONICAL_SESSION_DEFINITION"
    qualification: dict[str, Any] | None = None
    model_snapshot: dict[str, Any] | None = None
    materialization: dict[str, Any] | None = None


@dataclass(frozen=True)
class FeedConfig:
    """One configured provider feed for an instrument."""

    provider_id: str
    instrument_id: str
    timeframes: frozenset[str]
    historical: bool
    streaming: bool


class MarketDataFeed:
    """Bounded, governed market-feed coordinator.

    Holds configured provider adapters and the canonical instruments they
    may serve. Instruments and bars are resolved through the frozen III.1
    registry and normalizer, so provider spellings never reach consumers.
    """

    def __init__(
        self,
        registry: InstrumentRegistry,
        *,
        clock: Any = None,
        mode: FeedMode = FeedMode.OFFLINE_REPLAY,
        snapshots: GovernedSnapshotStore | None = None,
    ) -> None:
        self._registry = registry
        self._mode = mode
        self._providers: dict[str, Any] = {}
        self._feed_configs: dict[str, FeedConfig] = {}
        self._health: dict[str, dict[str, Any]] = {}
        self._bars: dict[tuple[str, str], tuple[Bar, ...]] = {}
        self._fixture_labels: dict[tuple[str, str], str] = {}
        self._sources: dict[tuple[str, str], ObservationSource] = {}
        self._last_ingest: dict[str, str] = {}
        self._snapshots: dict[str, ModelSnapshot] = {}
        self._materialization: dict[str, dict[str, Any]] = {}
        self._snapshot_store = snapshots or GovernedSnapshotStore()
        self._clock = clock
        self._configured_at: str | None = None
        # BA-59: optional read-only source of recorded historical observations
        # (the durable observation store).  Recorded history is not live data:
        # it is labelled RECORDED_REPLAY and never qualifies a live feed.
        self._history: Any = None

    @property
    def mode(self) -> FeedMode:
        return self._mode

    def _now(self) -> datetime:
        """The serving clock.  The service layer may read wall time; the
        deterministic III.1/III.2 kernels never do."""

        if self._clock is not None:
            return self._clock()
        return datetime.now(timezone.utc)

    @property
    def snapshots(self) -> GovernedSnapshotStore:
        """The one governed snapshot store (shared with Ask CEREBUS)."""

        return self._snapshot_store

    # -- configuration -----------------------------------------------------

    def configure_feed(
        self,
        provider_id: str,
        adapter: Any,
        instrument_ids: Sequence[str],
        *,
        source: ObservationSource = ObservationSource.SYNTHETIC_FIXTURE,
    ) -> None:
        """Register one provider adapter for the instruments it may serve.

        Registration alone does not qualify the feed; the instrument state
        stays CONFIGURED_NOT_QUALIFIED until a bounded source request is
        observed to succeed (readiness gate R3).
        """
        self._providers[provider_id] = adapter
        for instrument_id in instrument_ids:
            self._registry.get(instrument_id)  # fail closed on unknown
            try:
                schema = provider_schema(provider_id)
            except ConventionViolationError:
                continue  # provider has no normalization schema; not servable
            capabilities = getattr(adapter, "capabilities", None)
            cap = capabilities() if capabilities else None
            self._feed_configs[instrument_id] = FeedConfig(
                provider_id=provider_id,
                instrument_id=instrument_id,
                timeframes=frozenset(cap.timeframes) if cap else frozenset(),
                historical=bool(cap.historical) if cap else False,
                streaming=bool(cap.streaming) if cap else False,
            )
            self._health[instrument_id] = {
                "state": MarketState.CONFIGURED_NOT_QUALIFIED,
                "detail": "feed_registered_no_verified_window",
                "source": source.value,
                "qualified": False,
            }
            self._sources[(instrument_id, "M5")] = source
        self._configured_at = self._iso(self._now())

    def attach_history(self, history: Any) -> None:
        """Attach a read-only recorded-history reader (durable store)."""

        self._history = history

    def history_timeframes(self, instrument_id: str) -> tuple[str, ...]:
        if self._history is None:
            return ()
        try:
            return tuple(self._history.timeframes(instrument_id))
        except Exception:
            return ()

    def history_providers(
        self, instrument_id: str, timeframe: str | None = None
    ) -> tuple[dict[str, Any], ...]:
        """Provider/timeframe coverage inventory for recorded history (BA-60)."""

        if self._history is None or not hasattr(self._history, "providers"):
            return ()
        try:
            return tuple(self._history.providers(instrument_id, timeframe))
        except Exception:
            return ()

    def latest_recorded_close(
        self,
        instrument_id: str,
        timeframe: str,
        *,
        provider: str | None = None,
    ):
        """Close time of the newest recorded bar, or None if unavailable."""

        if self._history is None:
            return None
        try:
            rows = self._history.bars(
                instrument_id, timeframe, limit=1, provider=provider
            )
            if not rows:
                return None
            raw = str(rows[-1]["close_time"]).replace("Z", "+00:00")
            return datetime.fromisoformat(raw).astimezone(timezone.utc)
        except ProviderSelectionRequired:
            raise
        except Exception:
            return None

    def configured_instruments(self) -> tuple[str, ...]:
        return tuple(sorted(self._feed_configs))

    def feed_config(self, instrument_id: str) -> FeedConfig | None:
        return self._feed_configs.get(instrument_id)

    def instrument_serves_timeframe(self, instrument_id: str, timeframe: str) -> bool:
        """Whether the configured feed for an instrument admits a timeframe."""
        config = self._feed_configs.get(instrument_id)
        if config is not None and timeframe in config.timeframes:
            return True
        return timeframe in self.history_timeframes(instrument_id)

    # -- ingestion ---------------------------------------------------------

    def ingest_window(
        self,
        instrument_id: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        limit: int = 500,
        *,
        provenance: ProvenanceKind = ProvenanceKind.SYNTHETIC_FIXTURE,
        source_ref: str | None = None,
        fixture_label: str | None = None,
        source: ObservationSource | None = None,
    ) -> FeedResult:
        """Fetch and canonicalize one bounded window for an instrument.

        The provider is selected from the registered feed. Records flow
        through ``normalize_feed`` (III.1) so normalization, reconciliation
        and gap reporting are the kernel's, never the adapter's. Nothing is
        synthesized and no forming bar is ever treated as final.
        """
        config = self._feed_configs.get(instrument_id)
        if config is None:
            raise ConventionViolationError(f"no configured feed for {instrument_id!r}")
        if timeframe not in config.timeframes:
            raise UnsupportedTimeframeError(
                f"{instrument_id} feed does not serve timeframe {timeframe}"
            )
        provider = self._providers.get(config.provider_id)
        if provider is None:
            raise ConventionViolationError(
                f"provider {config.provider_id!r} is not wired"
            )

        from app.forge.market_data_ingest.contract import CandleRequest

        request = CandleRequest(
            instrument_id=instrument_id,
            timeframe=timeframe,
            start=start,
            end=end,
            limit=limit,
        )
        try:
            page = provider.fetch(request)
        except Exception as exc:  # provider failure is observed, never hidden
            self._health[instrument_id] = {
                "state": MarketState.PROVIDER_FAILURE,
                "detail": f"provider_request_failed:{type(exc).__name__}",
            }
            raise

        registry = self._registry
        cutoff = self._now()
        try:
            result = normalize_feed(
                [candled_to_mapping(c, config.provider_id, timeframe) for c in page.candles],
                config.provider_id,
                registry,
                observation_cutoff=cutoff,
                provenance=provenance,
                source_ref=source_ref,
            )
        except Exception as exc:
            self._health[instrument_id] = {
                "state": MarketState.PROVIDER_FAILURE,
                "detail": f"normalization_failed:{type(exc).__name__}",
            }
            raise

        key = (instrument_id, timeframe)
        self._bars[key] = result.bars
        if fixture_label is not None:
            self._fixture_labels[key] = fixture_label
        observation_source = source or self._sources.get(
            (instrument_id, timeframe), ObservationSource.SYNTHETIC_FIXTURE
        )
        self._sources[key] = observation_source
        self._last_ingest[instrument_id] = self._iso(cutoff)

        present = normalize_flags(result.quality_flags) - {QualityFlag.COMPLETE}
        if not result.bars:
            outcome_value = DataOutcome.NO_CALCULATION.value
        elif present:
            outcome_value = DataOutcome.DEGRADED.value
        else:
            outcome_value = DataOutcome.OK.value

        qualified, reason = self._qualify(result.bars, observation_source, outcome_value)
        if not result.bars:
            state = MarketState.UNAVAILABLE
        elif qualified:
            state = MarketState.READY
        else:
            state = MarketState.CONFIGURED_NOT_QUALIFIED
        self._health[instrument_id] = {
            "state": state,
            "detail": reason,
            "outcome": outcome_value,
            "flags": sorted(flag.value for flag in result.quality_flags),
            "source": observation_source.value,
            "qualified": qualified,
        }
        self._maybe_materialize(instrument_id, cutoff)
        return result

    # -- qualification -----------------------------------------------------

    def _qualify(
        self,
        bars: Sequence[Bar],
        source: ObservationSource,
        outcome_value: str,
    ) -> tuple[bool, str]:
        """Whether an observation set can be called a qualified live feed.

        Four independent gates, each of which alone blocks qualification:
        the observation must be live, every bar must be final, the outcome
        must not be degraded, and the data must not be stale.
        """

        if not bars:
            return False, "provider_returned_no_bars"
        if source is None:
            # No recorded observation source means no live claim can be made.
            source = ObservationSource.SYNTHETIC_FIXTURE
        if source is not ObservationSource.LIVE_PROVIDER:
            return False, f"{source.value.lower()}_observations_cannot_qualify"
        if any(bar.finality is not Finality.FINAL for bar in bars):
            return False, "non_final_observation_present"
        if outcome_value == DataOutcome.DEGRADED.value:
            return False, "degraded_quality_blocks_qualification"
        # Anti-contradiction: a live claim over synthetic provenance is refused.
        if all(
            bar.provenance is ProvenanceKind.SYNTHETIC_FIXTURE for bar in bars
        ):
            return False, "synthetic_provenance_cannot_be_live"
        if self._classify_freshness(bars[-1]) == "STALE":
            return False, "observation_is_stale"
        if self._classify_freshness(bars[-1]) == "FORMING":
            return False, "forming_observation_not_qualified"
        return True, "live_observation_verified"

    def _maybe_materialize(self, instrument_id: str, cutoff: datetime) -> None:
        """Run the sanctioned model pipeline over the freshly ingested bars.

        A model is materialized only for an instrument that has a registered
        canonical model.  Failure is recorded as a bounded limitation; it is
        never replaced by an ad-hoc calculation.
        """

        materializer = materializer_for(instrument_id)
        if materializer is None:
            self._materialization[instrument_id] = {
                "status": "NOT_MATERIALIZABLE",
                "reason": "no_canonical_model_registered_for_instrument",
            }
            return
        bars = self._latest_bars(instrument_id)
        if not bars:
            self._materialization[instrument_id] = {
                "status": "NO_BARS",
                "reason": "no_bar_set_available",
            }
            return
        try:
            snapshot = materializer.materialize(
                instrument_id=instrument_id, bars=bars, as_of=cutoff
            )
        except MaterializationUnavailable as exc:
            self._materialization[instrument_id] = {
                "status": "UNAVAILABLE",
                "reason": exc.limitation.value,
                "detail": exc.detail,
            }
            return
        except Exception as exc:  # runtime refusal is observed, never hidden
            self._materialization[instrument_id] = {
                "status": "REFUSED",
                "reason": f"runtime_refused:{type(exc).__name__}",
            }
            return
        self._snapshots[instrument_id] = snapshot
        self._snapshot_store.publish(snapshot)
        self._materialization[instrument_id] = {
            "status": "MATERIALIZED",
            "model_id": snapshot.model_id,
            "model_version": snapshot.model_version,
            "snapshot_id": snapshot.snapshot_id,
            "output_hash": snapshot.output_hash,
        }

    def load_fixture_window(
        self,
        instrument_id: str,
        timeframe: str,
        raw_candles: Sequence[Mapping[str, Any]],
        *,
        provider_id: str,
        fixture_label: str,
        is_synthetic: bool,
        cutoff: datetime | None = None,
    ) -> FeedResult:
        """Load a recorded or synthetic fixture window for demonstration.

        Fixture data is explicitly labelled and can never satisfy an
        evidence check. It exists so the private-alpha application can be
        demonstrated offline without any live provider credential.
        """
        config = self._feed_configs.get(instrument_id)
        if config is None:
            raise ConventionViolationError(f"no configured feed for {instrument_id!r}")
        if config.provider_id != provider_id:
            raise ConventionViolationError(
                f"fixture provider {provider_id} does not match feed {config.provider_id}"
            )

        from app.forge.market_data_ingest.contract import RawCandle, as_utc

        candles: list[Any] = []
        for raw in raw_candles:
            open_time = _parse_ts(raw["open_time"])
            close_time = _parse_ts(raw["close_time"])
            source_ts = _parse_ts(raw.get("source_timestamp", raw["open_time"]))
            candles.append(
                RawCandle(
                    provider_id=provider_id,
                    source_symbol=str(raw.get("symbol", "")),
                    instrument_id=instrument_id,
                    timeframe=timeframe,
                    open_time=open_time,
                    close_time=close_time,
                    open=Decimal(str(raw["open"])),
                    high=Decimal(str(raw["high"])),
                    low=Decimal(str(raw["low"])),
                    close=Decimal(str(raw["close"])),
                    volume=(
                        Decimal(str(raw["volume"]))
                        if raw.get("volume") is not None
                        else None
                    ),
                    source_timestamp=source_ts,
                    provenance=(
                        ProvenanceKind.SYNTHETIC_FIXTURE
                        if is_synthetic
                        else ProvenanceKind.SOURCE_SLICE
                    ),
                    source_ref=fixture_label if not is_synthetic else None,
                    adapter_version="MARKET_DATA_INGEST_V1",
                )
            )

        result = self.ingest_window(
            instrument_id=instrument_id,
            timeframe=timeframe,
            start=candles[0].open_time,
            end=candles[-1].close_time,
            limit=len(candles),
            provenance=(
                ProvenanceKind.SYNTHETIC_FIXTURE
                if is_synthetic
                else ProvenanceKind.SOURCE_SLICE
            ),
            source_ref=fixture_label if not is_synthetic else None,
            fixture_label=fixture_label,
            source=(
                ObservationSource.SYNTHETIC_FIXTURE
                if is_synthetic
                else ObservationSource.RECORDED_REPLAY
            ),
        )
        return result

    # -- reads -------------------------------------------------------------

    def instrument_state(self, instrument_id: str) -> dict[str, Any]:
        """Operational state for one instrument, with a bounded reason.

        Unknown (unregistered) instruments report NOT_CONFIGURED so that a
        queried-but-unregistered priority instrument (for example SPX, whose
        coverage is deferred per Book III planning) renders an honest
        unavailable state rather than a 404.
        """
        try:
            self._registry.get(instrument_id)
        except UnknownAliasError:
            return {
                "instrument_id": instrument_id,
                "state": MarketState.NOT_CONFIGURED,
                "reason": "instrument_not_registered",
                "provider": None,
                "last_observation": None,
            }
        health = self._health.get(instrument_id)
        if self.history_timeframes(instrument_id):
            latest = None
            try:
                latest = self._history.latest(instrument_id)
            except Exception:
                latest = None
            if latest is not None:
                return {
                    "instrument_id": instrument_id,
                    "state": MarketState.READY,
                    "reason": "recorded_historical_source_attached",
                    "provider": latest.get("provider"),
                    "last_observation": latest.get("close_time"),
                }
        if health is None:
            covers = self._covers(instrument_id)
            if not covers:
                return {
                    "instrument_id": instrument_id,
                    "state": MarketState.NOT_CONFIGURED,
                    "reason": "no_provider_feed",
                    "provider": None,
                    "last_observation": None,
                }
            return {
                "instrument_id": instrument_id,
                "state": MarketState.NOT_CONFIGURED,
                "reason": "provider_not_configured",
                "provider": None,
                "last_observation": None,
            }
        return {
            "instrument_id": instrument_id,
            "state": health["state"],
            "reason": health["detail"],
            "provider": self._feed_configs[instrument_id].provider_id
            if instrument_id in self._feed_configs
            else None,
            "last_observation": self._last_ingest.get(instrument_id),
        }

    def _covers(self, instrument_id: str) -> tuple[str, ...]:
        return tuple(
            pid
            for pid, adapter in self._providers.items()
            if hasattr(adapter, "capabilities")
            and instrument_id in adapter.capabilities().instruments
        )

    def market_view(self, instrument_id: str) -> MarketView:
        """Assemble the governed consumer view for one instrument.

        Unknown (unregistered) instruments raise ``UnknownAliasError`` so the
        HTTP boundary can return 404 UNKNOWN_INSTRUMENT. Registered but
        unconfigured instruments return an honest NOT_CONFIGURED view.
        """
        instrument = self._registry.get(instrument_id)  # raise on unknown
        state = self.instrument_state(instrument_id)
        health = self._health.get(instrument_id, {})

        bars = self._latest_bars(instrument_id)
        last_bar = bars[-1] if bars else None
        history_latest: dict[str, Any] | None = None
        if self.history_timeframes(instrument_id):
            try:
                history_latest = self._history.latest(instrument_id)
            except Exception:
                history_latest = None
        if history_latest is not None:
            tf = str(history_latest.get("timeframe") or "M1")
        elif last_bar is not None:
            tf = last_bar.timeframe
        else:
            tf = "M5"
        label = self._fixture_labels.get((instrument_id, tf), "")

        # Session alignment comes from a canonical session definition or is
        # reported as unresolved.  It is never derived from a rolling hour.
        session_state, session_basis = self._session_state(instrument)

        # Freshness classification from the last bar close vs the clock.
        freshness = self._classify_freshness(last_bar)

        snapshot = self._snapshots.get(instrument_id)
        active_model = self._active_model(instrument_id)
        directional_bias = self._directional_bias(instrument_id, snapshot, bars)
        levels = self._structural_levels(instrument_id, snapshot)
        setup_eligibility = self._setup_eligibility(instrument_id, snapshot)

        feed_config = self._feed_configs.get(instrument_id)
        history_tfs = self.history_timeframes(instrument_id)
        if history_tfs:
            ordered = [
                item
                for item in ("M1", "M5", "H1", "H4", "D1", "W1")
                if item in history_tfs
            ]
            feed_type = "/".join(ordered)
        else:
            feed_type = (
                "M5/H1" if (feed_config and feed_config.timeframes) else None
            )
        source = self._sources.get((instrument_id, tf))
        if history_latest is not None:
            source = ObservationSource.RECORDED_REPLAY
        if history_latest is not None:
            last_price = history_latest.get("close")
            last_observation = history_latest.get("close_time")
        else:
            last_price = format(last_bar.close, "f") if last_bar else None
            last_observation = self._iso(last_bar.close_time) if last_bar else None

        return MarketView(
            instrument_id=instrument_id,
            symbol=(instrument.symbol if instrument is not None else instrument_id),
            asset_class=(
                instrument.asset_class.value if instrument is not None else "UNKNOWN"
            ),
            state=MarketState(state["state"]),
            feed_type=feed_type,
            provider=state["provider"],
            last_price=last_price,
            last_observation=last_observation,
            freshness=freshness,
            session_state=session_state,
            daily_structure=self._structure(instrument_id, "D1"),
            weekly_structure=self._structure(instrument_id, "W1"),
            # BA-54 §3E: the monthly structure reads M1, not W1.
            monthly_structure=self._structure(instrument_id, "M1"),
            active_model=active_model,
            directional_bias=directional_bias,
            structural_levels=levels,
            setup_eligibility=setup_eligibility,
            evidence_available=snapshot is not None,
            data_is_recorded_fixture=(source is ObservationSource.RECORDED_REPLAY),
            data_is_synthetic=(
                source is ObservationSource.SYNTHETIC_FIXTURE
                or self._is_synthetic_label(label)
            ),
            as_of=self._iso(self._now()),
            data_source=source.value if source is not None else None,
            session_basis=session_basis,
            qualification=self._qualification_payload(instrument_id, snapshot, freshness),
            model_snapshot=snapshot.to_dict() if snapshot is not None else None,
            materialization=self._materialization.get(instrument_id),
        )

    def _qualification_payload(
        self,
        instrument_id: str,
        snapshot: ModelSnapshot | None,
        freshness: str,
    ) -> dict[str, Any]:
        """The separate axes §3D requires, never collapsed into one flag."""

        health = self._health.get(instrument_id, {})
        source = health.get("source")
        feed_config = self._feed_configs.get(instrument_id)
        history_tfs = self.history_timeframes(instrument_id)
        if source is None and history_tfs:
            source = ObservationSource.RECORDED_REPLAY.value
        coverage = set(feed_config.timeframes) if feed_config else set()
        coverage.update(history_tfs)
        return {
            "data_available": bool(self._latest_bars(instrument_id))
            or bool(history_tfs),
            "fixture_available": source in {
                ObservationSource.SYNTHETIC_FIXTURE.value,
                ObservationSource.RECORDED_REPLAY.value,
            },
            "recorded_history": bool(history_tfs),
            "provider_configured": feed_config is not None or bool(history_tfs),
            "provider_qualified": bool(health.get("qualified")),
            "live_observation_verified": source == ObservationSource.LIVE_PROVIDER.value
            and bool(health.get("qualified")),
            "freshness": freshness,
            "quality": health.get("outcome", DataOutcome.NO_CALCULATION.value),
            "coverage": sorted(coverage),
            "runtime_ready": snapshot is not None,
            "qualified_for_current_intelligence": bool(
                health.get("qualified") and freshness == "FRESH"
            ),
        }

    def admissibility(self, instrument_id: str) -> dict[str, Any]:
        """The separate admissibility axes for one instrument (BA-55 §8).

        A snapshot existing is not proof that a provider is qualified, that the
        observation is current or that it is fresh.  Every axis is returned
        independently so no consumer has to collapse them into one flag.
        """

        bars = self._latest_bars(instrument_id)
        last_bar = bars[-1] if bars else None
        tf = last_bar.timeframe if last_bar else "M5"
        freshness = self._classify_freshness(last_bar)
        snapshot = self._snapshots.get(instrument_id)
        payload = dict(
            self._qualification_payload(instrument_id, snapshot, freshness)
        )
        source = self._sources.get((instrument_id, tf))
        payload["data_source"] = source.value if source is not None else None
        payload["snapshot_exists"] = snapshot is not None
        payload["snapshot_historical"] = bool(
            snapshot is not None
            and snapshot.as_of != self._iso(self._now())
        )
        payload["snapshot_synthetic"] = bool(
            snapshot is None
            or getattr(snapshot, "provenance_class", "SYNTHETIC_FIXTURE")
            != "QUALIFIED_LIVE"
        )
        return payload

    def instruments(self) -> tuple[dict[str, Any], ...]:
        """Summary state for every known instrument."""
        result = []
        for instrument_id in self._registry.instrument_ids:
            instrument = self._registry.get(instrument_id)
            result.append(
                {
                    "instrument_id": instrument.instrument_id,
                    "symbol": instrument.symbol,
                    "asset_class": instrument.asset_class.value,
                    **self.instrument_state(instrument_id),
                }
            )
        return tuple(result)

    def bars_for(
        self,
        instrument_id: str,
        timeframe: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
        provider: str | None = None,
        as_of: datetime | None = None,
    ) -> tuple[BarSummary, ...]:
        """Return bounded, canonical bar summaries for one instrument.

        No raw provider payloads are returned; every bar is a normalized
        III.1 Bar with provider identity as provenance only.  BA-60 recorded
        reads are provider-scoped and completed-by-cutoff (``close_time`` at
        or before ``as_of`` / ``end``).
        """
        self._registry.get(instrument_id)  # fail closed on unknown
        key = (instrument_id, timeframe)
        bars = self._bars.get(key, ())
        if not bars and timeframe in self.history_timeframes(instrument_id):
            rows = self._history.bars(
                instrument_id,
                timeframe,
                start=start,
                end=end,
                limit=limit,
                provider=provider,
                as_of=as_of,
            )
            return tuple(BarSummary(**row) for row in rows)
        if provider is not None:
            bars = tuple(b for b in bars if b.provider == provider)
        if start is not None:
            start_utc = start.astimezone(timezone.utc)
            bars = tuple(b for b in bars if b.open_time >= start_utc)
        if end is not None:
            end_utc = end.astimezone(timezone.utc)
            bars = tuple(b for b in bars if b.open_time < end_utc)
        if as_of is not None:
            cutoff = as_of.astimezone(timezone.utc)
            bars = tuple(b for b in bars if b.close_time <= cutoff)
        bars = bars[-limit:]
        return tuple(
            BarSummary(
                instrument_id=b.instrument_id,
                timeframe=b.timeframe,
                open_time=self._iso(b.open_time),
                close_time=self._iso(b.close_time),
                open=format(b.open, "f"),
                high=format(b.high, "f"),
                low=format(b.low, "f"),
                close=format(b.close, "f"),
                volume=format(b.volume, "f") if b.volume is not None else None,
                provider=b.provider,
                finality=b.finality.value,
                source_timestamp=self._iso(b.source_timestamp),
                provenance=b.provenance.value,
            )
            for b in bars
        )

    def readiness(self) -> dict[str, Any]:
        """Overall feed readiness, computed from observed dependency state.

        No dependency is claimed healthy unless an observed success exists.
        """
        instrument_states = [
            self.instrument_state(iid) for iid in self._registry.instrument_ids
        ]
        configured = [
            s for s in instrument_states if s["state"] != MarketState.NOT_CONFIGURED.value
        ]
        ready = [s for s in instrument_states if s["state"] == MarketState.READY.value]
        failed = [
            s for s in instrument_states if s["state"] == MarketState.PROVIDER_FAILURE.value
        ]

        if not self._feed_configs:
            overall = MarketState.NOT_CONFIGURED
        elif failed:
            overall = MarketState.PROVIDER_FAILURE
        elif ready:
            overall = MarketState.READY
        elif configured:
            overall = MarketState.CONFIGURED_NOT_QUALIFIED
        else:
            overall = MarketState.NOT_CONFIGURED

        return {
            "service": "market_data",
            "status": overall.value,
            "configured_at": self._configured_at,
            "instruments": instrument_states,
            "summary": {
                "total": len(instrument_states),
                "configured": len(configured),
                "ready": len(ready),
                "failed": len(failed),
            },
            "note": "market_data readiness is observed, not inferred; "
            "NOT_CONFIGURED until an operator provisions a licensed feed",
        }

    # -- internals ---------------------------------------------------------

    def _latest_bars(self, instrument_id: str) -> tuple[Bar, ...]:
        best: tuple[Bar, ...] = ()
        for (iid, _tf), bars in self._bars.items():
            if iid == instrument_id and bars:
                if not best or bars[-1].close_time > best[-1].close_time:
                    best = bars
        return best

    def clock(self) -> datetime:
        """Current serving time for this feed."""

        return self._now()

    def _session_state(self, instrument: Instrument | None) -> tuple[str | None, str]:
        """Session membership from a canonical definition, or unresolved.

        BA-54 §3E: membership is never derived from an arbitrary rolling hour.
        A session is reported as OPEN/CLOSED only when a frozen III.1 session
        definition resolves for the instrument's model.  No definition is
        registered for the currently materializable family, so the honest
        answer is UNRESOLVED with the instrument's declared clocks named.
        """
        if instrument is None:
            return None, "NO_INSTRUMENT"
        clocks = ",".join(sorted(instrument.supported_clocks)) or "NONE"
        return None, f"NO_CANONICAL_SESSION_DEFINITION:{clocks}"

    def _classify_freshness(self, last_bar: Bar | None) -> str:
        now = self.clock()
        if last_bar is None:
            return "NO_OBSERVATION"
        if now is None:
            return "UNKNOWN"
        age = now - last_bar.close_time
        tf = timedelta(minutes=TIMEFRAME_MINUTES[last_bar.timeframe])
        if last_bar.finality is Finality.FINAL:
            if age <= tf:
                return "FRESH"
            return "STALE"
        return "FORMING"

    def _active_model(self, instrument_id: str) -> str | None:
        """The materialized model identity, or ``None`` when none exists.

        The identity always carries its exact version; there is no "latest".
        """
        snapshot = self._snapshots.get(instrument_id)
        if snapshot is None:
            return None
        return f"{snapshot.model_id}@{snapshot.model_version}"

    def _directional_bias(
        self,
        instrument_id: str,
        snapshot: ModelSnapshot | None,
        bars: Sequence[Bar],
    ) -> dict[str, Any] | None:
        """Direction only from a materialized model output, never from JS."""

        if snapshot is not None:
            return dict(snapshot.directional_state)
        if instrument_id not in self._registry.instrument_ids:
            return None
        if not bars:
            return {
                "side": None,
                "basis": "NO_BARS",
                "source": "NO_MODEL_OUTPUT",
            }
        return {
            "side": None,
            "basis": "MODEL_NOT_MATERIALIZED",
            "source": "NO_MODEL_OUTPUT",
            "materialization": self._materialization.get(instrument_id),
        }

    def _structural_levels(
        self, instrument_id: str, snapshot: ModelSnapshot | None
    ) -> tuple[dict[str, Any], ...]:
        """Structural levels only when the runtime produced them."""

        if snapshot is None:
            return ()
        return tuple(dict(level) for level in snapshot.structural_levels)

    def _setup_eligibility(
        self, instrument_id: str, snapshot: ModelSnapshot | None
    ) -> str | None:
        """Setup eligibility status from the runtime snapshot, or ``None``."""

        if snapshot is None:
            return None
        return str(snapshot.setup_eligibility.get("status", "UNKNOWN"))

    def _structure(self, instrument_id: str, timeframe: str) -> dict[str, Any] | None:
        bars = self._bars.get((instrument_id, timeframe), ())
        if not bars:
            summary = None
            if self._history is not None:
                try:
                    summary = self._history.summary(instrument_id, timeframe)
                except Exception:
                    summary = None
            if summary is None:
                return {"bars": 0, "span": "NO_DATA"}
            return {
                "bars": summary["bars"],
                "first_open": summary["first_open"],
                "last_open": summary["last_open"],
                "source": "RECORDED_HISTORY",
            }
        return {
            "bars": len(bars),
            "first_open": self._iso(bars[0].open_time),
            "last_close": self._iso(bars[-1].close_time),
        }

    def _is_synthetic_label(self, label: str) -> bool:
        return label.lower().startswith("synthetic")

    @staticmethod
    def _iso(value: datetime) -> str:
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_ts(value: Any) -> datetime:
    """Parse an ISO-8601 timestamp (with Z or offset) into aware UTC datetime."""
    text = str(value).replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ConventionViolationError("fixture timestamps must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def candled_to_mapping(
    candle: Any, provider_id: str, timeframe: str
) -> Mapping[str, Any]:
    """Adapt a RawCandle into the mapping shape normalize_feed expects.

    normalize_feed reads provider records through the provider schema table;
    this keeps RawCandle fields quarantined inside the adapter boundary.
    The schema's own key names are used so each provider's field conventions
    are honored (for example twelvedata publishes timeframe under "interval",
    not "timeframe").
    """
    schema = provider_schema(provider_id)

    def encode(moment: datetime) -> str:
        """Encode one instant in the provider's own timestamp style."""

        if schema.timestamp_style is TimestampStyle.EPOCH_SECONDS:
            return str(int(moment.timestamp()))
        return moment.isoformat().replace("+00:00", "Z")

    mapping: dict[str, Any] = {
        schema.symbol: candle.source_symbol,
        schema.timeframe: timeframe,
        schema.open_time: encode(candle.open_time),
        schema.open_price: format(candle.open, "f"),
        schema.high: format(candle.high, "f"),
        schema.low: format(candle.low, "f"),
        schema.close_price: format(candle.close, "f"),
        schema.volume: (
            format(candle.volume, "f") if candle.volume is not None else None
        ),
        schema.source_timestamp: encode(candle.source_timestamp),
    }
    if schema.close_time is not None:
        mapping[schema.close_time] = encode(candle.close_time)
    if schema.clock is not None and candle.clock_id is not None:
        mapping[schema.clock] = candle.clock_id
    return mapping


def _ingest_registry() -> InstrumentRegistry:
    from app.forge.market_data_ingest.registry import build_ingest_registry

    return build_ingest_registry()


#: Instruments the offline replay composition may serve.  XAUUSD is present
#: because it has a materializable canonical model; nothing else is added
#: without an operator-authorized source contract.
OFFLINE_REPLAY_INSTRUMENTS: tuple[str, ...] = ("XAUUSD",)


def build_market_feed(
    registry: InstrumentRegistry | None = None,
    *,
    clock: Any = None,
    mode: FeedMode = FeedMode.OFFLINE_REPLAY,
    instruments: Sequence[str] | None = None,
    snapshots: GovernedSnapshotStore | None = None,
    replay_provider: ReplayProvider | None = None,
) -> MarketDataFeed:
    """Compose the feed explicitly (BA-54 §3B).

    ``OFFLINE_REPLAY`` registers the in-memory replay adapter only: no socket is
    opened, no credential is read, and every bar is fixture provenance, so the
    feed can never report a qualified live observation.

    ``OPERATOR_LIVE`` deliberately refuses here.  A live composition needs an
    authorized provider adapter and a present credential, and neither is created
    from configuration: use :func:`build_operator_live_feed`.
    """

    resolved_registry = registry if registry is not None else _ingest_registry()
    feed = MarketDataFeed(
        resolved_registry,
        clock=clock,
        mode=mode,
        snapshots=snapshots,
    )

    if mode is FeedMode.OPERATOR_LIVE:
        raise ConventionViolationError(
            "operator live mode requires an explicit authorized provider "
            "composition; configuration alone never authorizes a network call"
        )

    provider = replay_provider or build_replay_provider(
        instruments or OFFLINE_REPLAY_INSTRUMENTS
    )
    servable = tuple(
        instrument_id
        for instrument_id in (instruments or OFFLINE_REPLAY_INSTRUMENTS)
        if instrument_id in provider.instruments
    )
    if servable:
        feed.configure_feed(
            provider.provider_id,
            provider,
            servable,
            source=ObservationSource.SYNTHETIC_FIXTURE,
        )
    return feed


def build_operator_live_feed(
    *,
    provider: Any,
    credentials_present: bool,
    instruments: Sequence[str],
    registry: InstrumentRegistry | None = None,
    clock: Any = None,
    snapshots: GovernedSnapshotStore | None = None,
) -> MarketDataFeed:
    """Operator-authorized live composition.

    Two independent facts must both hold before a network-capable adapter is
    registered: the operator explicitly supplied the adapter, and the credential
    it needs is present.  Either one missing refuses, and nothing is registered.
    """

    if not credentials_present:
        raise ConventionViolationError(
            "operator live mode requires a present credential; refusing to "
            "register a provider without one"
        )
    if provider is None:
        raise ConventionViolationError("operator live mode requires an adapter")
    feed = MarketDataFeed(
        registry if registry is not None else _ingest_registry(),
        clock=clock,
        mode=FeedMode.OPERATOR_LIVE,
        snapshots=snapshots,
    )
    feed.configure_feed(
        getattr(provider, "provider_id", "operator_provider"),
        provider,
        instruments,
        source=ObservationSource.LIVE_PROVIDER,
    )
    return feed
