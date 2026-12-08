"""Statistic identity registry seam (BA-54 §4, EV-GATE-09).

A statistic is not a number.  It is a number plus the identity that makes the
number mean something:

    population · sample size · conditioning event · target definition ·
    measure · units

This module makes that identity a required constructor argument, so a bare
percentage cannot be represented at all.  The registry records the source
provenance of each statistic and its ratification state.

**Ratification is not claimed here.**  Every entry is ``UNRATIFIED`` until the
corpus owner ratifies it; EV-GATE-09 stays OPEN.  The registry exists so a
governed surface can serve a source-backed statistic *with* its identity while
saying plainly that the identity has not been ratified as a product statistic.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

from .canonical_research import EvidenceRecord

__all__ = [
    "EV_GATE_09",
    "STATISTIC_REGISTRY_STATUS",
    "StatisticIdentity",
    "StatisticEntry",
    "StatisticRegistry",
    "build_statistic_registry",
    "MEASURE_UNITS",
]

#: The gate this seam belongs to.  It does not close it.
EV_GATE_09 = "EV-GATE-09"

STATISTIC_REGISTRY_STATUS = "UNRATIFIED"

#: Measure -> admissible units.  An unlisted measure is not servable.
MEASURE_UNITS: Mapping[str, frozenset[str]] = {
    "CONDITIONAL_COMPLETION": frozenset({"RATIO"}),
    "AUC": frozenset({"RATIO"}),
    "CORRELATION": frozenset({"RATIO"}),
}


class StatisticRatification(str, Enum):
    """Product-statistic ratification state (owner-controlled)."""

    UNRATIFIED = "UNRATIFIED"
    RATIFIED = "RATIFIED"
    WITHDRAWN = "WITHDRAWN"


@dataclass(frozen=True)
class StatisticIdentity:
    """The identity a statistic cannot exist without."""

    population: str
    sample_size: int
    conditioning_event: str
    target_definition: str
    measure: str
    units: str

    def __post_init__(self) -> None:
        for name in (
            "population",
            "conditioning_event",
            "target_definition",
            "measure",
            "units",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"a statistic identity requires a non-empty {name}")
        if not isinstance(self.sample_size, int) or self.sample_size <= 0:
            raise ValueError("a statistic identity requires a positive sample size")
        admissible = MEASURE_UNITS.get(self.measure)
        if admissible is None:
            raise ValueError(f"measure {self.measure!r} is not a registered statistic measure")
        if self.units not in admissible:
            raise ValueError(
                f"measure {self.measure!r} does not admit units {self.units!r}"
            )

    def to_dict(self) -> dict:
        return {
            "population": self.population,
            "sample_size": self.sample_size,
            "conditioning_event": self.conditioning_event,
            "target_definition": self.target_definition,
            "measure": self.measure,
            "units": self.units,
        }


@dataclass(frozen=True)
class StatisticEntry:
    """One registered statistic: identity + source + ratification state."""

    evidence_id: str
    identity: StatisticIdentity
    reported_value: str
    numerator: int
    denominator: int
    source_path: str
    content_digest: str
    research_generation: str | None
    oos_status: str
    ratification: StatisticRatification = StatisticRatification.UNRATIFIED
    limitations: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "evidence_id": self.evidence_id,
            "statistic": self.identity.to_dict(),
            "reported_value": self.reported_value,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "source_path": self.source_path,
            "content_digest": self.content_digest,
            "research_generation": self.research_generation,
            "oos_status": self.oos_status,
            "ratification": self.ratification.value,
            "gate": EV_GATE_09,
            "limitations": list(self.limitations),
        }


class StatisticRegistry:
    """Read-only collection of source-backed statistics with their identity."""

    def __init__(self, entries: Iterable[StatisticEntry] = ()) -> None:
        self._entries: dict[str, StatisticEntry] = {}
        for entry in entries:
            self._entries[entry.evidence_id] = entry

    def get(self, evidence_id: str) -> StatisticEntry | None:
        return self._entries.get(evidence_id)

    def entries(self) -> tuple[StatisticEntry, ...]:
        return tuple(self._entries[key] for key in sorted(self._entries))

    def as_dict(self) -> dict[str, dict]:
        return {key: self._entries[key].to_dict() for key in sorted(self._entries)}

    def status(self) -> dict:
        """Honest registry status: nothing here is ratified."""

        ratified = [
            entry.evidence_id
            for entry in self._entries.values()
            if entry.ratification is StatisticRatification.RATIFIED
        ]
        return {
            "gate": EV_GATE_09,
            "status": STATISTIC_REGISTRY_STATUS if not ratified else "RATIFIED",
            "registered": len(self._entries),
            "ratified": len(ratified),
            "note": (
                "statistics are source-backed and carry their full identity; "
                "product ratification requires owner approval, so this registry "
                "does not close EV-GATE-09"
            ),
        }


def build_statistic_registry(
    records: Iterable[EvidenceRecord],
) -> StatisticRegistry:
    """Register every evidence card that states a complete statistic identity.

    A card missing the identity fields is skipped rather than completed with a
    default; the caller sees it in the evidence inventory as incomplete.
    """

    entries: list[StatisticEntry] = []
    for record in records:
        if record.measure is None or record.units is None:
            continue
        if record.sample_size is None or record.denominator is None:
            continue
        if record.numerator is None:
            continue
        if record.population is None:
            continue
        conditioning = record.conditioning_event or _conditioning_from_claim(record)
        if conditioning is None:
            continue
        target = _target_from_title(record)
        try:
            identity = StatisticIdentity(
                population=record.population,
                sample_size=record.sample_size,
                conditioning_event=conditioning,
                target_definition=target,
                measure=record.measure,
                units=record.units,
            )
        except ValueError:
            continue
        entries.append(
            StatisticEntry(
                evidence_id=record.evidence_id,
                identity=identity,
                reported_value=record.reported_rate
                or f"{record.numerator}/{record.denominator}",
                numerator=record.numerator,
                denominator=record.denominator,
                source_path=record.source_path,
                content_digest=record.content_digest,
                research_generation=record.research_generation,
                oos_status=record.oos_status,
                limitations=record.limitations,
            )
        )
    return StatisticRegistry(entries)


def _conditioning_from_claim(record: EvidenceRecord) -> str | None:
    """Use the card's exact claim as the conditioning statement, when stated."""

    return record.exact_claim


def _target_from_title(record: EvidenceRecord) -> str:
    """The card title names the target; it is source text, not an inference."""

    return record.title or record.evidence_id
