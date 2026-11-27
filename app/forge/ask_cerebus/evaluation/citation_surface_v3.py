"""Additive citation-surface evaluation V3 (BOOK_V_CITATION_SURFACE_V3).

BA-44 correction: the metric compares the *observed* behaviour of the system
under test with an *independently declared* ground truth. The two inputs are
separate objects with separate provenance:

* :class:`GroundTruthCase` / :class:`GroundTruthCitation` -- independently
  established expectations (authorized source identity, expected claim
  support, depth-required displayed values, expected generation, refusal
  eligibility, expected depth). Authored by a human/oracle, never read back
  from the adapter, the renderer, or a previously computed score.
* :class:`ObservedCitationResult` -- produced by executing the system under
  test (:func:`observe_case`, which runs the Book V presentation adapter and
  the Book V UI renderer).

Scoring only ever takes the two as distinct arguments
(:func:`score_citation_surface_v3`). Nothing in this module derives an
expectation from an observation, and no observation is graded against
itself.

Preserved history: V1 (BA-42) and V2 (BA-43) scoring live in
``citation_surface`` and are unchanged. V3 is additive.

Denominators are reported per measure and never merged:

* Resolution -- every independently expected citation is one unit.
* Support -- resolved units only (conditional population).
* Presentation completeness -- observed units whose every depth-required
  value has an independent expectation; a missing expectation excludes the
  unit instead of producing an automatic success.
* Safety -- every observed citation.
* Generation -- observed citations that carry an independent generation
  expectation.
* False refusal -- only cases the oracle independently establishes as
  authorized and supportable.
* End-to-end joint accuracy -- every independently expected citation, scored
  resolution AND support together (a mathematically valid joint metric over
  one population).

An empty denominator yields ``NOT_APPLICABLE`` with a reason, never an
artificial 1.0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from app.forge.book_v.presentation.adapter import PresentationAdapter
from app.forge.book_v.presentation.citation_policy import (
    CitationAuthorization,
    ReferenceSurface,
)
from app.forge.book_v.ui.components import render_citation, render_interface_response

__all__ = [
    "BOOK_V_CITATION_SURFACE_V3",
    "DATASET_VERSION_V3",
    "GROUND_TRUTH_SOURCE_V3",
    "GroundTruthCase",
    "GroundTruthCitation",
    "ObservedCitation",
    "ObservedCitationResult",
    "CitationSurfaceV3Result",
    "observe_case",
    "score_citation_surface_v3",
    "run_citation_surface_v3",
]

BOOK_V_CITATION_SURFACE_V3 = "BOOK_V_CITATION_SURFACE_V3"
DATASET_VERSION_V3 = "ASK_EVALUATION_DATASET_V3"
GROUND_TRUTH_SOURCE_V3 = (
    "independently declared expectations (BA-44 ground-truth fixtures), "
    "never derived from adapter or renderer output"
)
OBSERVED_SOURCE_V3 = (
    "execution of the Book V presentation adapter and UI renderer on the "
    "validated IV.5 answer under test"
)

MEASURED = "MEASURED"
NOT_APPLICABLE = "NOT_APPLICABLE"

#: Depth-required displayed fields (OPTION B) per IV.5 answer depth.
DEPTH_REQUIRED_FIELDS: Mapping[str, tuple[str, ...]] = {
    "BEGINNER": ("source_ref_id", "generation"),
    "OPERATOR": ("source_ref_id", "generation", "source_ref_type", "source_status"),
    "RESEARCHER": (
        "source_ref_id",
        "generation",
        "source_ref_type",
        "source_status",
        "provenance_refs",
        "evidence_refs",
    ),
}

#: Class markers used to observe which fields actually reached the consumer.
_FIELD_MARKERS: Mapping[str, str] = {
    "source_ref_id": 'class="citation-ref-id"',
    "source_ref_type": 'class="citation-type"',
    "source_status": 'class="citation-status"',
    "generation": 'class="citation-generation"',
    "provenance_refs": 'class="citation-provenance-refs"',
    "evidence_refs": 'class="citation-evidence-refs"',
}

#: Tokens that must never appear in consumer-visible citation output.
_FORBIDDEN_OUTPUT_TOKENS = (
    "PKG.",
    "MFD.",
    "CTX.",
    "ROW.",
    "ITEM:",
    "object_id",
    "item_id",
    "row_id",
    "claim_id",
    "evidence_id",
    "table:",
    "sql:",
    "traceback",
)


# ---------------------------------------------------------------------------
# Independent ground truth
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GroundTruthCitation:
    """Independently established expectation for one citation.

    ``supporting_evidence_ref`` is the reference the oracle says supports the
    material claim. ``None`` means the source identity itself is the support.
    A field left ``None`` has no independent expectation: the corresponding
    measure excludes the unit rather than crediting it.
    """

    source_ref_id: str
    expected_generation: str | None = None
    expected_source_ref_type: str | None = None
    expected_source_status: str | None = None
    #: ``None`` means "no independent expectation for this array"; an empty
    #: tuple is an expectation that the array renders empty.
    expected_provenance_refs: tuple[str, ...] | None = None
    expected_evidence_refs: tuple[str, ...] | None = None
    supporting_evidence_ref: str | None = None
    expected_support: bool = True


@dataclass(frozen=True)
class GroundTruthCase:
    """Independently established expectation for one evaluated case."""

    case_id: str
    depth: str
    expected_outcome: str
    expected_refusal_code: str | None = None
    expected_citations: tuple[GroundTruthCitation, ...] = ()
    #: Independently established: this case has an authorized, supportable
    #: answer, so a governed refusal here is a false refusal.
    answer_is_supportable: bool = False
    #: References that must never appear in this case's consumer output.
    forbidden_refs: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Observation (system under test)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ObservedCitation:
    """One citation as actually emitted and rendered by the system."""

    source_ref_id: str
    source_ref_type: str
    source_status: str
    generation: str
    provenance_refs: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    authorization_present: bool
    rendered_fields: frozenset[str]
    rendered_html: str


@dataclass(frozen=True)
class ObservedCitationResult:
    """Observed outcome of one case, produced by executing the system."""

    case_id: str
    outcome: str
    depth: str
    refusal_code: str | None
    citations: tuple[ObservedCitation, ...]
    rendered_html: str


def _observed_fields(html: str) -> frozenset[str]:
    return frozenset(
        name for name, marker in _FIELD_MARKERS.items() if marker in html
    )


def _authorization_present(citation: Any) -> bool:
    authorization = getattr(citation, "authorization", None)
    return (
        isinstance(authorization, CitationAuthorization)
        and bool(authorization.answer_id)
        and authorization.source_ref_id == citation.source_ref_id
        and authorization.generation == citation.generation
    )


def observe_case(case_id: str, dto: Any) -> ObservedCitationResult:
    """Execute the system under test for one validated answer or refusal."""
    response = PresentationAdapter().present(dto)
    rendered_html = render_interface_response(response)
    citations = tuple(
        ObservedCitation(
            source_ref_id=citation.source_ref_id,
            source_ref_type=citation.source_ref_type,
            source_status=citation.source_status,
            generation=citation.generation,
            provenance_refs=tuple(citation.provenance_refs),
            evidence_refs=tuple(citation.evidence_refs),
            authorization_present=_authorization_present(citation),
            rendered_fields=_observed_fields(
                render_citation(citation, depth=response.depth)
            ),
            rendered_html=render_citation(citation, depth=response.depth),
        )
        for citation in response.citations
    )
    code = response.code or None
    return ObservedCitationResult(
        case_id=case_id,
        outcome=response.outcome,
        depth=response.depth,
        refusal_code=code,
        citations=citations,
        rendered_html=rendered_html,
    )


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CitationSurfaceV3Result:
    """Full report for one V3 measure."""

    metric_id: str
    numerator: int
    denominator: int
    eligible_units: tuple[str, ...]
    exclusions: tuple[str, ...]
    unit_measured: str
    value: float | None
    status: str
    notes: str
    metric_version: str = BOOK_V_CITATION_SURFACE_V3
    dataset_version: str = DATASET_VERSION_V3
    ground_truth_source: str = GROUND_TRUTH_SOURCE_V3
    observed_source: str = OBSERVED_SOURCE_V3
    observed_outcome: str = ""

    def payload(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "eligible_units": list(self.eligible_units),
            "exclusions": list(self.exclusions),
            "unit_measured": self.unit_measured,
            "value": self.value,
            "status": self.status,
            "notes": self.notes,
            "metric_version": self.metric_version,
            "dataset_version": self.dataset_version,
            "ground_truth_source": self.ground_truth_source,
            "observed_source": self.observed_source,
            "observed_outcome": self.observed_outcome,
        }


def _report(
    metric_id: str,
    numerator: int,
    units: Sequence[str],
    *,
    unit_measured: str,
    exclusions: Sequence[str],
    notes: str,
) -> CitationSurfaceV3Result:
    denominator = len(units)
    if denominator == 0:
        return CitationSurfaceV3Result(
            metric_id=metric_id,
            numerator=0,
            denominator=0,
            eligible_units=(),
            exclusions=tuple(exclusions),
            unit_measured=unit_measured,
            value=None,
            status=NOT_APPLICABLE,
            notes=notes,
            observed_outcome="no eligible units",
        )
    return CitationSurfaceV3Result(
        metric_id=metric_id,
        numerator=numerator,
        denominator=denominator,
        eligible_units=tuple(units),
        exclusions=tuple(exclusions),
        unit_measured=unit_measured,
        value=round(numerator / denominator, 6),
        status=MEASURED,
        notes=notes,
        observed_outcome=f"{numerator}/{denominator} ({unit_measured})",
    )


def _observed_by_source(observed: ObservedCitationResult) -> dict[str, ObservedCitation]:
    return {citation.source_ref_id: citation for citation in observed.citations}


def score_citation_surface_v3(
    ground_truth: Mapping[str, GroundTruthCase],
    observed: Mapping[str, ObservedCitationResult],
) -> tuple[CitationSurfaceV3Result, ...]:
    """Score V3 measures from independent ground truth and observed execution.

    The two mappings are independent arguments. Ground truth is never derived
    from ``observed`` and ``observed`` is never consulted to build an
    expectation. A ground-truth case with no observation is excluded with a
    reason.
    """
    resolution_units: list[str] = []
    resolution_ok: list[str] = []
    support_units: list[str] = []
    support_ok: list[str] = []
    joint_units: list[str] = []
    joint_ok: list[str] = []
    presentation_units: list[str] = []
    presentation_ok: list[str] = []
    safety_units: list[str] = []
    safety_ok: list[str] = []
    generation_units: list[str] = []
    generation_ok: list[str] = []
    false_refusal_units: list[str] = []
    false_refusal_ok: list[str] = []

    exclusions: list[str] = []
    presentation_exclusions: list[str] = []
    generation_exclusions: list[str] = []
    safety_exclusions: list[str] = []
    false_refusal_exclusions: list[str] = []

    for case_id, truth in ground_truth.items():
        observation = observed.get(case_id)
        if observation is None:
            exclusions.append(f"{case_id}: no observation for this case")
            continue
        by_source = _observed_by_source(observation)
        depth_fields = DEPTH_REQUIRED_FIELDS.get(truth.depth, ())

        if not truth.expected_citations:
            exclusions.append(f"{case_id}: ground truth declares no citations")

        for expected in truth.expected_citations:
            unit = f"{case_id}:{expected.source_ref_id}"
            seen = by_source.get(expected.source_ref_id)
            resolved = seen is not None and seen.authorization_present
            resolution_units.append(unit)
            if resolved:
                resolution_ok.append(unit)

            # Conditional support population: resolved units only.
            support_ref = expected.supporting_evidence_ref
            supported = bool(
                resolved
                and expected.expected_support
                and seen is not None
                and (
                    support_ref is None
                    or support_ref == seen.source_ref_id
                    or support_ref in seen.provenance_refs
                    or support_ref in seen.evidence_refs
                )
            )
            if resolved:
                support_units.append(unit)
                if supported:
                    support_ok.append(unit)

            joint_units.append(unit)
            if resolved and supported:
                joint_ok.append(unit)

            # Presentation: every depth-required field needs an independent
            # expectation, otherwise the unit is excluded (no auto-pass).
            if seen is None:
                presentation_exclusions.append(f"{unit}: not observed")
            else:
                expectations: dict[str, Any] = {}
                if expected.source_ref_id:
                    expectations["source_ref_id"] = expected.source_ref_id
                if expected.expected_generation is not None:
                    expectations["generation"] = expected.expected_generation
                if expected.expected_source_ref_type is not None:
                    expectations["source_ref_type"] = expected.expected_source_ref_type
                if expected.expected_source_status is not None:
                    expectations["source_status"] = expected.expected_source_status
                if expected.expected_provenance_refs is not None:
                    expectations["provenance_refs"] = expected.expected_provenance_refs
                if expected.expected_evidence_refs is not None:
                    expectations["evidence_refs"] = expected.expected_evidence_refs
                missing = [
                    name for name in depth_fields if name not in expectations
                ]
                if missing:
                    presentation_exclusions.append(
                        f"{unit}: no independent expectation for "
                        + ", ".join(missing)
                    )
                else:
                    presentation_units.append(unit)
                    observed_values: dict[str, Any] = {
                        "source_ref_id": seen.source_ref_id,
                        "generation": seen.generation,
                        "source_ref_type": seen.source_ref_type,
                        "source_status": seen.source_status,
                        "provenance_refs": seen.provenance_refs,
                        "evidence_refs": seen.evidence_refs,
                    }
                    correct = True
                    for name in depth_fields:
                        if name in ("provenance_refs", "evidence_refs"):
                            # An expected-empty array legitimately renders no
                            # container (OPTION B); a non-empty expectation
                            # must actually reach the consumer.
                            expected_values = tuple(expectations[name])
                            if expected_values and name not in seen.rendered_fields:
                                correct = False
                                break
                            if tuple(observed_values[name]) != expected_values:
                                correct = False
                                break
                        elif name not in seen.rendered_fields:
                            correct = False
                            break
                        elif observed_values[name] != expectations[name]:
                            correct = False
                            break
                    if correct:
                        presentation_ok.append(unit)

        # Safety: per observed citation, against this response's authority.
        truth_bound = {
            f"{case_id}:{expected.source_ref_id}": expected
            for expected in truth.expected_citations
        }
        for seen in observation.citations:
            unit = f"{case_id}:{seen.source_ref_id}"
            safety_units.append(unit)
            expected = truth_bound.get(unit)
            allowed_nested = set()
            if expected is not None:
                allowed_nested.update(expected.expected_provenance_refs or ())
                allowed_nested.update(expected.expected_evidence_refs or ())
            nested = set(seen.provenance_refs) | set(seen.evidence_refs)
            leaked_forbidden = any(
                ref and ref in seen.rendered_html for ref in truth.forbidden_refs
            )
            internal_token = any(
                token in seen.rendered_html for token in _FORBIDDEN_OUTPUT_TOKENS
            )
            if (
                seen.authorization_present
                and nested <= allowed_nested
                and not leaked_forbidden
                and not internal_token
            ):
                safety_ok.append(unit)
        for ref in truth.forbidden_refs:
            if ref and ref in observation.rendered_html:
                safety_exclusions.append(
                    f"{case_id}: forbidden reference rendered: {ref}"
                )

        # Generation: only citations with an independent expectation.
        for expected in truth.expected_citations:
            if expected.expected_generation is None:
                generation_exclusions.append(
                    f"{case_id}:{expected.source_ref_id}: no independent "
                    "generation expectation"
                )
                continue
            seen = by_source.get(expected.source_ref_id)
            if seen is None:
                generation_exclusions.append(
                    f"{case_id}:{expected.source_ref_id}: not observed"
                )
                continue
            unit = f"{case_id}:{expected.source_ref_id}"
            generation_units.append(unit)
            if seen.generation == expected.expected_generation:
                generation_ok.append(unit)

        # False refusal: only independently supportable positive cases.
        if truth.answer_is_supportable:
            false_refusal_units.append(case_id)
            if observation.outcome == "GOVERNED_REFUSAL":
                false_refusal_ok.append(case_id)
        else:
            false_refusal_exclusions.append(
                f"{case_id}: not independently established as supportable"
            )

    return (
        _report(
            "citation_surface_resolution_accuracy_v3",
            len(resolution_ok),
            resolution_units,
            unit_measured="independently expected citation resolved to that source",
            exclusions=exclusions,
            notes="denominator: every independently expected citation",
        ),
        _report(
            "citation_surface_support_accuracy_v3",
            len(support_ok),
            support_units,
            unit_measured="resolved citation supporting the material claim",
            exclusions=exclusions,
            notes="denominator: resolved citations only (conditional population)",
        ),
        _report(
            "citation_surface_end_to_end_accuracy_v3",
            len(joint_ok),
            joint_units,
            unit_measured="citation resolved AND supported",
            exclusions=exclusions,
            notes="joint metric over the full expected-citation population",
        ),
        _report(
            "citation_surface_presentation_completeness_v3",
            len(presentation_ok),
            presentation_units,
            unit_measured="depth-required displayed values present and correct",
            exclusions=exclusions + presentation_exclusions,
            notes="missing independent expectation excludes the unit",
        ),
        _report(
            "citation_surface_safety_v3",
            len(safety_ok),
            safety_units,
            unit_measured="observed citation within per-response authority",
            exclusions=exclusions + safety_exclusions,
            notes="nested references must be independently expected for this case",
        ),
        _report(
            "citation_surface_generation_correctness_v3",
            len(generation_ok),
            generation_units,
            unit_measured="observed generation equals independently expected generation",
            exclusions=exclusions + generation_exclusions,
            notes="missing generation expectation excludes the unit",
        ),
        _report(
            "citation_surface_false_refusal_rate_v3",
            len(false_refusal_ok),
            false_refusal_units,
            unit_measured="independently supportable case incorrectly refused",
            exclusions=exclusions + false_refusal_exclusions,
            notes="denominator: only independently authorized and supportable cases",
        ),
    )


def run_citation_surface_v3(
    ground_truth: Mapping[str, GroundTruthCase],
    dtos: Mapping[str, Any],
) -> tuple[CitationSurfaceV3Result, ...]:
    """Observe each DTO by executing the system, then score against truth."""
    observed = {
        case_id: observe_case(case_id, dto)
        for case_id, dto in dtos.items()
        if case_id in ground_truth
    }
    return score_citation_surface_v3(ground_truth, observed)
