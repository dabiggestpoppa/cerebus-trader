"""Model materialization: canonical bars -> real CEREBUS model output (BA-54 §6).

This module is the *only* place where the connected application turns market
data into a model state.  It does not calculate a bias, a level or a setup
itself.  It performs the sanctioned pipeline:

    canonical bars
      -> III.2 range measurement (the Asian seed)
      -> family-typed inputs
      -> III.3 model runtime (exact model id + version)
      -> III.3 model output (replay-hashed)
      -> governed snapshot for the application

Selection is evidence-driven.  ``XAU.GAME.L1_L2_L3.V1`` is materialized first
because it is the smallest family with (a) a frozen canonical model card in this
repository, (b) a registered III.3 runtime, (c) two source-backed evidence
cards, and (d) a measurement it needs — the Asian seed range — that III.2 can
produce from normalized M5 bars with no calibration table.

What is deliberately **not** reported: a directional bias.  The XAU runtime
declares ``DirectionBias.none()`` because the canonical model is not a direction
oracle; the snapshot therefore reports the seed's *measured* range direction as
a measurement fact and states plainly that the model declares no bias.  It does
not upgrade a measurement into a model direction.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, time, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Sequence

from app.forge.market_data import (
    CLOCK_REGISTRY_VERSION,
    MARKET_DATA_SCHEMA_VERSION,
    SESSION_REGISTRY_VERSION,
    DataOutcome,
)
from app.forge.market_data.bars import Bar, Finality
from app.forge.market_data.quality import QualityFlag, QualityPolicy
from app.forge.measurements import (
    MEASUREMENT_ENGINE_VERSION,
    Provenance,
    measure_range,
)
from app.forge.model_runtime.contract import ModelRequest
from app.forge.model_runtime.errors import ModelRuntimeError
from app.forge.model_runtime.registry import resolve
from app.forge.model_runtime.xau_game import XauGameInputs
from app.forge.model_runtime import xau_game

__all__ = [
    "XAU_MODEL_ID",
    "XAU_MODEL_VERSION",
    "MATERIALIZABLE_MODELS",
    "MaterializationLimitation",
    "ModelSnapshot",
    "XauGameMaterializer",
    "materializer_for",
    "available_models",
]

XAU_MODEL_ID = "XAU.GAME.L1_L2_L3.V1"
XAU_MODEL_VERSION = "V1"

#: The models this build can materialize from normalized bars, with the exact
#: reason each one is materializable.  Everything not listed stays explicitly
#: unavailable rather than being approximated.
MATERIALIZABLE_MODELS: dict[str, tuple[str, str]] = {
    "XAUUSD": (XAU_MODEL_ID, XAU_MODEL_VERSION),
}

#: Observation provenance classes (BA-55 §6/§8).  A fixture replay is not
#: interchangeable with a qualified live observation: nothing is promoted
#: upward without an explicit authorization fact.
PROVENANCE_FIXTURE_REPLAY = "FIXTURE_REPLAY"
PROVENANCE_SYNTHETIC_FIXTURE = "SYNTHETIC_FIXTURE"
PROVENANCE_QUALIFIED_LIVE = "QUALIFIED_LIVE"

DECLARED_PROVENANCE_CLASSES: tuple[str, ...] = (
    PROVENANCE_FIXTURE_REPLAY,
    PROVENANCE_SYNTHETIC_FIXTURE,
    PROVENANCE_QUALIFIED_LIVE,
)

_FIXTURE_PROVIDER_NAMES = frozenset(
    {
        "fake_alpha",
        "replay",
        "fixture",
        "deterministic_fixture",
        "synthetic",
        # Recorded operator MT5 slice: FIXTURE_REPLAY (recorded, not live).
        "mt5_xauusd_pro",
    }
)


def provenance_class_for(
    source_provenance: str, *, qualified_live: bool = False
) -> str:
    """Classify a snapshot's observation provenance.

    Nothing is inferred upward: a fixture provider stays a fixture, and only an
    explicit ``qualified_live`` claim yields ``QUALIFIED_LIVE``.
    """

    if qualified_live:
        return PROVENANCE_QUALIFIED_LIVE
    names = {
        part.strip().lower()
        for part in str(source_provenance or "").split(",")
        if part.strip()
    }
    if names and names <= _FIXTURE_PROVIDER_NAMES:
        return PROVENANCE_FIXTURE_REPLAY
    return PROVENANCE_SYNTHETIC_FIXTURE


class MaterializationLimitation(str, Enum):
    """Bounded reasons a snapshot field is not available."""

    COORDINATE_PROJECTION_NOT_APPLIED = "COORDINATE_PROJECTION_NOT_APPLIED"
    MODEL_DECLARES_NO_DIRECTION = "MODEL_DECLARES_NO_DIRECTION"
    SETUP_ELIGIBILITY_NOT_EVALUATED = "SETUP_ELIGIBILITY_NOT_EVALUATED"
    SEED_MEASUREMENT_UNAVAILABLE = "SEED_MEASUREMENT_UNAVAILABLE"
    INSTRUMENT_NOT_MATERIALIZABLE = "INSTRUMENT_NOT_MATERIALIZABLE"
    NO_CLOSED_BARS = "NO_CLOSED_BARS"


@dataclass(frozen=True)
class ModelSnapshot:
    """A governed, serializable view of one materialized model output."""

    instrument_id: str
    model_id: str
    model_version: str
    model_runtime_version: str
    layer: str
    as_of: str
    data_cutoff: str
    model_state: str
    sub_states: tuple[dict[str, Any], ...]
    directional_state: dict[str, Any]
    structural_levels: tuple[dict[str, Any], ...]
    setup_eligibility: dict[str, Any]
    quality: str
    warnings: tuple[str, ...]
    no_go: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    explanation_facts: tuple[dict[str, Any], ...]
    output_hash: str
    snapshot_id: str
    snapshot_digest: str
    input_bar_count: int
    input_digest: str
    source_provenance: str
    limitations: tuple[str, ...]
    seed: dict[str, Any] | None
    #: BA-55 §6: fixture / synthetic / qualified-live separation.  Persisted
    #: with the snapshot so a recorded replay can never satisfy a current
    #: market request by looking like a live observation.
    provenance_class: str = PROVENANCE_SYNTHETIC_FIXTURE

    def to_dict(self) -> dict[str, Any]:
        return {
            "instrument_id": self.instrument_id,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "model_runtime_version": self.model_runtime_version,
            "layer": self.layer,
            "as_of": self.as_of,
            "data_cutoff": self.data_cutoff,
            "model_state": self.model_state,
            "sub_states": [dict(item) for item in self.sub_states],
            "directional_state": dict(self.directional_state),
            "structural_levels": [dict(item) for item in self.structural_levels],
            "setup_eligibility": dict(self.setup_eligibility),
            "quality": self.quality,
            "warnings": list(self.warnings),
            "no_go": list(self.no_go),
            "evidence_refs": list(self.evidence_refs),
            "explanation_facts": [dict(item) for item in self.explanation_facts],
            "output_hash": self.output_hash,
            "snapshot_id": self.snapshot_id,
            "snapshot_digest": self.snapshot_digest,
            "input_bar_count": self.input_bar_count,
            "input_digest": self.input_digest,
            "source_provenance": self.source_provenance,
            "limitations": list(self.limitations),
            "seed": dict(self.seed) if self.seed else None,
            "provenance_class": self.provenance_class,
        }


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if is_dataclass(value):
        return asdict(value)
    raise TypeError(f"cannot serialize {type(value).__name__}")


def _snapshot_digest(payload: dict[str, Any]) -> str:
    blob = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=_json_default
    )
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


#: Declared quality policy for the materialized family.  A gap or a non-final
#: bar blocks the calculation; the softer defects degrade it.
XAU_QUALITY_POLICY = QualityPolicy(
    model_id=XAU_MODEL_ID,
    model_version=XAU_MODEL_VERSION,
    blocking=frozenset(
        {QualityFlag.GAP, QualityFlag.NONFINAL, QualityFlag.UNSUPPORTED_CLOCK}
    ),
    warning=frozenset(
        {
            QualityFlag.DUPLICATE,
            QualityFlag.REVISED,
            QualityFlag.STALE,
            QualityFlag.OUTLIER_SOURCE,
        }
    ),
)


class XauGameMaterializer:
    """Materialize ``XAU.GAME.L1_L2_L3.V1`` from closed canonical bars."""

    model_id = XAU_MODEL_ID
    model_version = XAU_MODEL_VERSION
    instrument_id = "XAUUSD"

    def __init__(self, *, clock_id: str = "America/New_York") -> None:
        self.clock_id = clock_id
        self.session_id = "ASIAN_RANGE"
        self._entry = resolve(self.model_id, self.model_version)

    # -- helpers -----------------------------------------------------------

    @staticmethod
    def _closed_bars(bars: Sequence[Bar], as_of: datetime) -> tuple[Bar, ...]:
        """Only finalized bars that closed at or before ``as_of``.

        Two independent protections: the III.1 finality fact, and the cutoff
        comparison.  A forming bar can never enter the measurement.
        """

        cutoff = as_of.astimezone(timezone.utc)
        return tuple(
            bar
            for bar in bars
            if bar.finality is Finality.FINAL and bar.close_time <= cutoff
        )

    @staticmethod
    def _seed_window(
        bars: Sequence[Bar], as_of: datetime
    ) -> tuple[Bar, ...]:
        """The Asian seed window for the ``as_of`` trading day.

        The window is the canonical Asian session of the same UTC date as the
        cutoff: ``00:00``-``08:00`` America/New_York.  Bars are selected from
        the session's own open, never from a rolling hour.
        """

        from app.forge.market_data.clocks import named_clock, session_bounds_utc

        local_day = as_of.astimezone(timezone.utc).date()
        try:
            start_utc, end_utc = session_bounds_utc(
                local_day, time(0, 0), time(8, 0), named_clock("America/New_York")
            )
        except Exception:  # unsupported clock -> no seed, never a guess
            return ()
        return tuple(
            bar
            for bar in bars
            if start_utc <= bar.open_time and bar.close_time <= end_utc
        )

    # -- materialization ---------------------------------------------------

    def materialize(
        self,
        *,
        instrument_id: str,
        bars: Sequence[Bar],
        as_of: datetime,
        prior_state: Any = None,
    ) -> ModelSnapshot:
        """Run the full sanctioned pipeline for one cutoff."""

        if instrument_id != self.instrument_id:
            raise MaterializationUnavailable(
                MaterializationLimitation.INSTRUMENT_NOT_MATERIALIZABLE,
                f"{instrument_id} has no materializable canonical model in this build",
            )

        cutoff = as_of.astimezone(timezone.utc)
        closed = self._closed_bars(bars, cutoff)
        if not closed:
            raise MaterializationUnavailable(
                MaterializationLimitation.NO_CLOSED_BARS,
                "no finalized bar closed at or before the cutoff",
            )

        seed_bars = self._seed_window(closed, cutoff)
        if not seed_bars:
            raise MaterializationUnavailable(
                MaterializationLimitation.SEED_MEASUREMENT_UNAVAILABLE,
                "the Asian seed window contains no finalized bar",
            )

        from app.forge.market_data_ingest.registry import build_ingest_registry

        instrument = build_ingest_registry().get(self.instrument_id)
        provenance = Provenance(
            instrument_id=self.instrument_id,
            clock_id=self.clock_id,
            session_id=self.session_id,
            calculation_timestamp=cutoff,
        )
        seed = measure_range(
            seed_bars,
            instrument=instrument,
            provenance=provenance,
            observation_cutoff=cutoff,
            quality_policy=XAU_QUALITY_POLICY,
        )

        inputs = XauGameInputs(seed=seed)
        request = ModelRequest(
            model_id=self.model_id,
            model_version=self.model_version,
            instrument_id=self.instrument_id,
            inputs=inputs,
            calculation_timestamp=cutoff,
            calibration_key=(
                self._entry.calibration_bindings[0]
                if self._entry.calibration_bindings
                else None
            ),
            market_data_schema_version=MARKET_DATA_SCHEMA_VERSION,
            clock_registry_version=CLOCK_REGISTRY_VERSION,
            session_registry_version=SESSION_REGISTRY_VERSION,
            measurement_engine_version=MEASUREMENT_ENGINE_VERSION,
            prior_state=prior_state,
            clock_id=self.clock_id,
            session_id=self.session_id,
        )
        output = xau_game.evaluate(request)

        limitations = [
            MaterializationLimitation.COORDINATE_PROJECTION_NOT_APPLIED.value,
            MaterializationLimitation.SETUP_ELIGIBILITY_NOT_EVALUATED.value,
        ]
        if output.direction_bias.side is None:
            limitations.append(
                MaterializationLimitation.MODEL_DECLARES_NO_DIRECTION.value
            )

        seed_payload = {
            "high": format(seed.high.value, "f"),
            "low": format(seed.low.value, "f"),
            "midpoint": format(seed.midpoint.value, "f"),
            "size": format(seed.size.value, "f"),
            "native_unit": seed.size.unit.value,
            "direction": seed.direction.value,
            "close_location": format(seed.close_location, "f"),
            "consumed_fraction": format(seed.consumed_fraction, "f"),
            "breakout_return_state": seed.breakout_return_state.value,
            "window_digest": seed.source_window.input_digest,
            "bar_count": seed.source_window.bar_count,
            "definition": f"{seed.definition_id}@{seed.definition_version}",
        }

        directional_state = {
            "model_declares_direction": output.direction_bias.side is not None,
            "side": (
                output.direction_bias.side.value
                if output.direction_bias.side is not None
                else None
            ),
            "basis": "MODEL_DECLARES_NONE",
            # The seed direction is a *measurement* of the canonical Asian
            # range.  It is reported as such and is never relabelled as a
            # model output.
            "measured_range_direction": seed.direction.value,
            "measured_direction_source": (
                f"{seed.definition_id}@{seed.definition_version}"
            ),
            "source": "III.3_MODEL_OUTPUT",
        }

        snapshot_id = f"{output.model_id}@{output.model_version}:{output.output_hash[:16]}"
        payload = {
            "instrument_id": self.instrument_id,
            "model_id": output.model_id,
            "model_version": output.model_version,
            "model_runtime_version": output.model_runtime_version,
            "layer": output.layer.value,
            "as_of": cutoff,
            "data_cutoff": cutoff,
            "model_state": output.model_state,
            "sub_states": [
                {"label": s.label, "layer": s.layer.value, "state": s.state}
                for s in output.sub_states
            ],
            "directional_state": directional_state,
            "quality": output.quality_state.value,
            "warnings": [w.value for w in output.warnings],
            "no_go": [r.value for r in output.no_go],
            "evidence_refs": list(output.evidence_refs),
            "output_hash": output.output_hash,
            "input_digest": seed.source_window.input_digest,
            "seed": seed_payload,
        }

        return ModelSnapshot(
            instrument_id=self.instrument_id,
            model_id=output.model_id,
            model_version=output.model_version,
            model_runtime_version=output.model_runtime_version,
            layer=output.layer.value,
            as_of=cutoff.isoformat().replace("+00:00", "Z"),
            data_cutoff=cutoff.isoformat().replace("+00:00", "Z"),
            model_state=output.model_state,
            sub_states=(
                {
                    "label": s.label,
                    "layer": s.layer.value,
                    "state": s.state,
                    "fact_ids": list(s.fact_ids),
                }
                for s in output.sub_states
            ),
            directional_state=directional_state,
            structural_levels=tuple(
                {
                    "level_id": level.level_id,
                    "level_kind": level.level_kind.value,
                    "family": level.family,
                    "level": format(level.level, "f") if level.level is not None else None,
                    "price": format(level.price, "f") if level.price is not None else None,
                    "active": level.active,
                    "source_ref": level.source_ref,
                }
                for level in output.levels
            ),
            setup_eligibility={
                "eligible": None,
                "status": MaterializationLimitation.SETUP_ELIGIBILITY_NOT_EVALUATED.value,
                "note": (
                    "III.5 setup eligibility is not evaluated by this build; "
                    "production_authorization is "
                    f"{output.production_authorization.value} and confers no "
                    "trade eligibility"
                ),
            },
            quality=output.quality_state.value,
            warnings=tuple(w.value for w in output.warnings),
            no_go=tuple(r.value for r in output.no_go),
            evidence_refs=tuple(output.evidence_refs),
            explanation_facts=tuple(
                {
                    "fact_id": fact.fact_id,
                    "rule_id": fact.rule_id,
                    "rule_version": fact.rule_version,
                    "source_ref": fact.source_ref,
                    "payload": [list(pair) for pair in fact.payload],
                }
                for fact in output.explanation_facts
            ),
            output_hash=output.output_hash,
            snapshot_id=snapshot_id,
            snapshot_digest=_snapshot_digest(payload),
            input_bar_count=seed.source_window.bar_count,
            input_digest=seed.source_window.input_digest,
            source_provenance=",".join(
                sorted({bar.provider for bar in seed_bars})
            ),
            limitations=tuple(limitations),
            seed=seed_payload,
            provenance_class=provenance_class_for(
                ",".join(sorted({bar.provider for bar in seed_bars}))
            ),
        )


class MaterializationUnavailable(RuntimeError):
    """The model could not be materialized for a bounded, named reason."""

    def __init__(self, limitation: MaterializationLimitation, detail: str) -> None:
        super().__init__(detail)
        self.limitation = limitation
        self.detail = detail


def materializer_for(instrument_id: str) -> XauGameMaterializer | None:
    """The materializer for an instrument, or ``None`` when none exists."""

    if instrument_id not in MATERIALIZABLE_MODELS:
        return None
    return XauGameMaterializer()


def available_models() -> dict[str, dict[str, str]]:
    """The materialization table, for readiness and the models surface."""

    return {
        instrument_id: {
            "model_id": model_id,
            "model_version": version,
            "runtime": "app.forge.model_runtime",
            "status": "MATERIALIZABLE",
        }
        for instrument_id, (model_id, version) in MATERIALIZABLE_MODELS.items()
    }
