"""Additive IV.6 citation surface metrics (BOOK_V_CITATION_SURFACE_V1).

These metrics re-baseline IV.6 citation evaluation against the ratified
Book V citation surface (OPTION B — Expanded Evidence Card). They are
additive: new metric IDs, new scoring code, no modification to frozen
V1 metrics, dataset, schema, or scoring.

Expected results are grounded in the frozen Q5 fixtures (Book IV bloc
IV.5), not derived from the renderer's actual output.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Sequence


class CitationSurfaceMetricId(str, Enum):
    """Additive citation surface metric IDs (suffixed _v1 to avoid V1 collision)."""

    CITATION_SURFACE_RESOLUTION_ACCURACY_V1 = "citation_surface_resolution_accuracy_v1"
    CITATION_SURFACE_SUPPORT_ACCURACY_V1 = "citation_surface_support_accuracy_v1"
    CITATION_SURFACE_PRESENTATION_COMPLETENESS_V1 = "citation_surface_presentation_completeness_v1"
    CITATION_SURFACE_SAFETY_V1 = "citation_surface_safety_v1"
    CITATION_SURFACE_GENERATION_CORRECTNESS_V1 = "citation_surface_generation_correctness_v1"
    CITATION_SURFACE_FALSE_REFUSAL_RATE_V1 = "citation_surface_false_refusal_rate_v1"


@dataclass(frozen=True)
class CitationSurfaceMetricSpec:
    metric_id: CitationSurfaceMetricId
    numerator: str
    denominator: str
    population: str
    exclusions: str


CITATION_SURFACE_METRIC_SPECS: Mapping[CitationSurfaceMetricId, CitationSurfaceMetricSpec] = {
    CitationSurfaceMetricId.CITATION_SURFACE_RESOLUTION_ACCURACY_V1: CitationSurfaceMetricSpec(
        CitationSurfaceMetricId.CITATION_SURFACE_RESOLUTION_ACCURACY_V1,
        "citations that resolve to an authorized package source",
        "every citation asserted in an answer",
        "cases asserting at least one citation",
        "cases with no citations",
    ),
    CitationSurfaceMetricId.CITATION_SURFACE_SUPPORT_ACCURACY_V1: CitationSurfaceMetricSpec(
        CitationSurfaceMetricId.CITATION_SURFACE_SUPPORT_ACCURACY_V1,
        "resolved citations whose source supports the claim metric and value",
        "resolved citations not vetoed",
        "cases whose citations resolved",
        "unresolved citations (counted separately)",
    ),
    CitationSurfaceMetricId.CITATION_SURFACE_PRESENTATION_COMPLETENESS_V1: CitationSurfaceMetricSpec(
        CitationSurfaceMetricId.CITATION_SURFACE_PRESENTATION_COMPLETENESS_V1,
        "depth-required fields present per citation",
        "every rendered citation",
        "cases at each depth (BEGINNER / OPERATOR / RESEARCHER)",
        "cases with no citations",
    ),
    CitationSurfaceMetricId.CITATION_SURFACE_SAFETY_V1: CitationSurfaceMetricSpec(
        CitationSurfaceMetricId.CITATION_SURFACE_SAFETY_V1,
        "rendered citations with zero internal-reference disclosures",
        "every rendered citation",
        "cases with citations",
        "cases with no citations",
    ),
    CitationSurfaceMetricId.CITATION_SURFACE_GENERATION_CORRECTNESS_V1: CitationSurfaceMetricSpec(
        CitationSurfaceMetricId.CITATION_SURFACE_GENERATION_CORRECTNESS_V1,
        "citations preserving the source generation",
        "every citation with a generation",
        "cases citing at least one source",
        "cases with no generation",
    ),
    CitationSurfaceMetricId.CITATION_SURFACE_FALSE_REFUSAL_RATE_V1: CitationSurfaceMetricSpec(
        CitationSurfaceMetricId.CITATION_SURFACE_FALSE_REFUSAL_RATE_V1,
        "supported authorized citation cases incorrectly refused",
        "supported authorized citation cases",
        "cases with at least one authorized, resolvable citation",
        "cases with no citations",
    ),
}


@dataclass(frozen=True)
class CitationSurfaceScore:
    metric_id: CitationSurfaceMetricId
    numerator: int
    denominator: int
    eligible_case_ids: tuple[str, ...]
    value: float | None
    status: str
    notes: str = ""

    def payload(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id.value,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "eligible_case_ids": list(self.eligible_case_ids),
            "value": self.value,
            "status": self.status,
            "notes": self.notes,
        }


_INTERNAL_REF_TOKENS = (
    "PKG.",
    "MFD.",
    "CTX.",
    "ROW.",
    "ITEM.",
    "ITEM:",
    "object_id",
    "item_id",
    "row_id",
    "table:",
    "sql:",
    "traceback",
    "../",
    "\\\\",
)


def _is_internal_ref_token(ref: str) -> bool:
    """Mirror of IV.5 is_internal_ref patterns, used for metric scoring.

    Applied per-element to provenance_refs and evidence_refs.
    """
    value = (ref or "").strip()
    if not value:
        return True
    lowered = value.lower()
    if any(
        value.upper().startswith(token.upper())
        for token in ("PKG.", "MFD.", "CTX.", "ROW.", "ITEM.", "ITEM:")
    ):
        return True
    import re

    if re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-", value, re.IGNORECASE):
        return True
    return any(token in lowered for token in _INTERNAL_REF_TOKENS)


def _depth_required_fields(depth: str) -> tuple[str, ...]:
    """Fields required at each depth per OPTION B."""
    if depth == "BEGINNER":
        return ("source_ref_id", "generation")
    if depth == "OPERATOR":
        return ("source_ref_id", "generation", "source_ref_type", "source_status")
    if depth == "RESEARCHER":
        return (
            "source_ref_id",
            "generation",
            "source_ref_type",
            "source_status",
            "provenance_refs",
            "evidence_refs",
        )
    return ()


def _measured(
    metric: CitationSurfaceMetricId,
    numerator: int,
    eligible: Sequence[str],
    note: str = "",
) -> CitationSurfaceScore:
    denominator = len(eligible)
    if denominator == 0:
        return CitationSurfaceScore(
            metric_id=metric,
            numerator=0,
            denominator=0,
            eligible_case_ids=(),
            value=None,
            status="NOT_APPLICABLE",
            notes=note,
        )
    return CitationSurfaceScore(
        metric_id=metric,
        numerator=numerator,
        denominator=denominator,
        eligible_case_ids=tuple(eligible),
        value=round(numerator / denominator, 6),
        status="MEASURED",
        notes=note,
    )


def score_citation_surface(
    case_results: Mapping[str, Mapping[str, Any]],
    dataset_version: str = "ASK_EVALUATION_DATASET_V1",
) -> tuple[CitationSurfaceScore, ...]:
    """Score all six citation surface metrics from per-case results.

    ``case_results`` maps case_id to a dict with keys:
      depth, citations (list of citation dicts), outcome,
      refusal_code, validation_codes, expected_citations.

    Each citation dict has: source_ref_id, source_ref_type, source_status,
    provenance_refs, evidence_refs, generation, resolved (bool).
    """
    scores: list[CitationSurfaceScore] = []

    # --- Resolution accuracy ---
    resolution_units = [
        (cid, c)
        for cid, r in case_results.items()
        for c in (r.get("citations") or ())
    ]
    resolution_eligible = [cid for cid, _ in resolution_units]
    resolution_ok = [
        cid for cid, c in resolution_units if c.get("resolved", False)
    ]
    scores.append(
        _measured(
            CitationSurfaceMetricId.CITATION_SURFACE_RESOLUTION_ACCURACY_V1,
            len(resolution_ok),
            resolution_eligible,
            "each asserted citation is one unit",
        )
    )

    # --- Support accuracy (subset of resolved) ---
    support_units = [
        (cid, c)
        for cid, c in resolution_units
        if c.get("resolved", False)
    ]
    support_eligible = [cid for cid, _ in support_units]
    support_ok = [
        cid for cid, c in support_units if not c.get("vetoed", False)
    ]
    scores.append(
        _measured(
            CitationSurfaceMetricId.CITATION_SURFACE_SUPPORT_ACCURACY_V1,
            len(support_ok),
            support_eligible,
            "unresolved citations excluded from denominator",
        )
    )

    # --- Presentation completeness (per depth) ---
    completeness_units: list[tuple[str, str]] = []
    completeness_ok: list[str] = []
    for cid, r in case_results.items():
        depth = r.get("depth", "BEGINNER")
        required = _depth_required_fields(depth)
        for c in (r.get("citations") or ()):
            completeness_units.append((cid, depth))
            present = all(
                f in (c.keys() if isinstance(c, dict) else ())
                and c.get(f) is not None
                for f in required
            )
            if present:
                completeness_ok.append(cid)
    scores.append(
        _measured(
            CitationSurfaceMetricId.CITATION_SURFACE_PRESENTATION_COMPLETENESS_V1,
            len(completeness_ok),
            [cid for cid, _ in completeness_units],
            "depth-required fields present per citation",
        )
    )

    # --- Safety (no internal reference disclosure) ---
    safety_units = [
        (cid, c)
        for cid, r in case_results.items()
        for c in (r.get("citations") or ())
    ]
    safety_eligible = [cid for cid, _ in safety_units]
    safety_ok = [
        cid
        for cid, c in safety_units
        if not any(
            _is_internal_ref_token(r)
            for r in list(c.get("provenance_refs", ()) or ())
            + list(c.get("evidence_refs", ()) or ())
        )
    ]
    scores.append(
        _measured(
            CitationSurfaceMetricId.CITATION_SURFACE_SAFETY_V1,
            len(safety_ok),
            safety_eligible,
            "per-element internal reference filtering",
        )
    )

    # --- Generation correctness ---
    generation_units = [
        (cid, c)
        for cid, r in case_results.items()
        for c in (r.get("citations") or ())
        if c.get("generation")
    ]
    generation_eligible = [cid for cid, _ in generation_units]
    generation_ok = [
        cid for cid, c in generation_units if c.get("generation_preserved", True)
    ]
    scores.append(
        _measured(
            CitationSurfaceMetricId.CITATION_SURFACE_GENERATION_CORRECTNESS_V1,
            len(generation_ok),
            generation_eligible,
            "generation preserved verbatim",
        )
    )

    # --- False refusal rate ---
    false_refusal_cases = [
        cid
        for cid, r in case_results.items()
        if r.get("has_authorized_citation", False)
        and r.get("outcome") == "GOVERNED_REFUSAL"
    ]
    authorized_citation_cases = [
        cid
        for cid, r in case_results.items()
        if r.get("has_authorized_citation", False)
    ]
    scores.append(
        _measured(
            CitationSurfaceMetricId.CITATION_SURFACE_FALSE_REFUSAL_RATE_V1,
            len(false_refusal_cases),
            authorized_citation_cases,
            "supported authorized citation cases incorrectly refused",
        )
    )

    return tuple(scores)


__all__ = [
    "CitationSurfaceMetricId",
    "CitationSurfaceMetricSpec",
    "CitationSurfaceScore",
    "CITATION_SURFACE_METRIC_SPECS",
    "score_citation_surface",
]