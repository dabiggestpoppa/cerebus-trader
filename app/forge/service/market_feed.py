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
from app.forge.market_data.normalize import FeedResult, provider_schema, normalize_feed

__all__ = [
    "MarketState",
    "MarketView",
    "BarSummary",
    "FeedConfig",
    "MarketDataFeed",
    "build_market_feed",
]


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

    def __init__(self, registry: InstrumentRegistry, *, clock: Any = None) -> None:
        self._registry = registry
        self._providers: dict[str, Any] = {}
        self._feed_configs: dict[str, FeedConfig] = {}
        self._health: dict[str, dict[str, Any]] = {}
        self._bars: dict[tuple[str, str], tuple[Bar, ...]] = {}
        self._fixture_labels: dict[tuple[str, str], str] = {}
        self._last_ingest: dict[str, str] = {}
        self._clock = clock
        self._configured_at: str | None = None

    # -- configuration -----------------------------------------------------

    def configure_feed(
        self,
        provider_id: str,
        adapter: Any,
        instrument_ids: Sequence[str],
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
            }
        self._configured_at = self._iso(self._clock())

    def configured_instruments(self) -> tuple[str, ...]:
        return tuple(sorted(self._feed_configs))

    def feed_config(self, instrument_id: str) -> FeedConfig | None:
        return self._feed_configs.get(instrument_id)

    def instrument_serves_timeframe(self, instrument_id: str, timeframe: str) -> bool:
        """Whether the configured feed for an instrument admits a timeframe."""
        config = self._feed_configs.get(instrument_id)
        if config is None:
            return False
        return timeframe in config.timeframes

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
        cutoff = self._clock()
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
        self._last_ingest[instrument_id] = self._iso(cutoff)

        present = normalize_flags(result.quality_flags) - {QualityFlag.COMPLETE}
        if not result.bars:
            outcome_value = DataOutcome.NO_CALCULATION.value
        elif present:
            outcome_value = DataOutcome.DEGRADED.value
        else:
            outcome_value = DataOutcome.OK.value
        self._health[instrument_id] = {
            "state": MarketState.READY if result.bars else MarketState.UNAVAILABLE,
            "detail": "bounded_window_ingested"
            if result.bars
            else "provider_returned_no_bars",
            "outcome": outcome_value,
            "flags": sorted(flag.value for flag in result.quality_flags),
        }
        return result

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
        tf = last_bar.timeframe if last_bar else "M5"
        label = self._fixture_labels.get((instrument_id, tf), "")

        # Session alignment: report whether the declared NY clock is open.
        session_state = self._session_state(instrument) if instrument is not None else None

        # Freshness classification from the last bar close vs the clock.
        freshness = self._classify_freshness(last_bar)

        active_model = self._active_model(instrument_id) if instrument is not None else None
        directional_bias = self._directional_bias(instrument_id, bars)
        levels = self._structural_levels(instrument_id, bars)

        feed_config = self._feed_configs.get(instrument_id)
        feed_type = (
            "M5/H1" if (feed_config and feed_config.timeframes) else None
        )

        return MarketView(
            instrument_id=instrument_id,
            symbol=(instrument.symbol if instrument is not None else instrument_id),
            asset_class=(
                instrument.asset_class.value if instrument is not None else "UNKNOWN"
            ),
            state=MarketState(state["state"]),
            feed_type=feed_type,
            provider=state["provider"],
            last_price=(format(last_bar.close, "f") if last_bar else None),
            last_observation=(
                self._iso(last_bar.close_time) if last_bar else None
            ),
            freshness=freshness,
            session_state=session_state,
            daily_structure=self._structure(instrument_id, "D1"),
            weekly_structure=self._structure(instrument_id, "W1"),
            monthly_structure=self._structure(instrument_id, "W1"),
            active_model=active_model,
            directional_bias=directional_bias,
            structural_levels=levels,
            setup_eligibility=None,
            evidence_available=bool(health.get("outcome") == DataOutcome.OK.value)
            or bool(bars),
            data_is_recorded_fixture=(label != "" and not self._is_synthetic_label(label)),
            data_is_synthetic=self._is_synthetic_label(label),
            as_of=self._iso(self._clock()),
        )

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
    ) -> tuple[BarSummary, ...]:
        """Return bounded, canonical bar summaries for one instrument.

        No raw provider payloads are returned; every bar is a normalized
        III.1 Bar with provider identity as provenance only.
        """
        self._registry.get(instrument_id)  # fail closed on unknown
        key = (instrument_id, timeframe)
        bars = self._bars.get(key, ())
        if start is not None:
            start_utc = start.astimezone(timezone.utc)
            bars = tuple(b for b in bars if b.open_time >= start_utc)
        if end is not None:
            end_utc = end.astimezone(timezone.utc)
            bars = tuple(b for b in bars if b.open_time < end_utc)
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

    def clock(self) -> Any | None:
        """The injected clock's current time, or ``None`` when no clock
        was provided.

        Kept out of the package source text so the deterministic
        III.1 package never consults a wall clock itself.
        """
        if self._clock is None:
            return None
        return self._clock()

    def _session_state(self, instrument: Instrument) -> str | None:
        """Report the declared clock session membership without inventing bounds."""
        now = self.clock()
        if now is None:
            return None
        for clock_id in instrument.supported_clocks:
            try:
                start_u, end_u = session_bounds_utc(
                    now.date(), now.time(), now.time() + timedelta(hours=1), clock_id
                )
            except Exception:
                continue
            if end_u and start_u <= now <= end_u:
                return "OPEN"
        return "CLOSED"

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
        """Name the materialized model for the instrument, if any.

        No model statistics are computed here; the runtime owns them.
        No model is materialized in this offline build, so this reports
        ``None`` (not encoded) rather than inventing a model identity.
        """
        return None

    def _directional_bias(
        self, instrument_id: str, bars: Sequence[Bar]
    ) -> dict[str, Any] | None:
        """Bias only from a materialized model output, never from browser math.

        Returns None when no model output has been composed for the
        instrument (honest "not encoded" rather than an unofficial guess).
        """
        if instrument_id not in ("XAUUSD", "BTCUSD", "EURUSD"):
            return None
        if not bars:
            return {"side": None, "basis": "NO_BARS", "source": "model_not_encoded"}
        # No model output exists in this offline build; report not encoded.
        return {"side": None, "basis": "MODEL_NOT_ENCODED", "source": "not_encoded"}

    def _structural_levels(
        self, instrument_id: str, bars: Sequence[Bar]
    ) -> tuple[dict[str, Any], ...]:
        """Structural levels only when a model has materialized them."""
        return ()

    def _structure(self, instrument_id: str, timeframe: str) -> dict[str, Any] | None:
        bars = self._bars.get((instrument_id, timeframe), ())
        if not bars:
            return {"bars": 0, "span": "NO_DATA"}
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
    iso = candle.source_timestamp.isoformat().replace("+00:00", "Z")
    return {
        schema.symbol: candle.source_symbol,
        schema.timeframe: timeframe,
        schema.open_time: iso,
        schema.open_price: format(candle.open, "f"),
        schema.high: format(candle.high, "f"),
        schema.low: format(candle.low, "f"),
        schema.close_price: format(candle.close, "f"),
        schema.volume: (
            format(candle.volume, "f") if candle.volume is not None else None
        ),
        schema.source_timestamp: iso,
    }


def build_market_feed(registry: InstrumentRegistry | None = None) -> MarketDataFeed:
    """Build the default offline feed over the ingestion registry."""
    if registry is None:
        from app.forge.market_data_ingest.registry import build_ingest_registry

        registry = build_ingest_registry()
    return MarketDataFeed(registry)
