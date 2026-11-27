"""Additive citation-surface evaluation V4 (``BOOK_V_CITATION_SURFACE_V4``).

BA-45 correction of the Book V citation evaluation. V1 (BA-42), V2 (BA-43) and
V3 (BA-44) are preserved unchanged; V4 is additive and supersedes none of them
in the historical record.

Seven defects V3 could not see, and what V4 does instead
--------------------------------------------------------

1. *Support expectations that pointed at the citation's own source.* A V3
   ``supporting_evidence_ref`` defaulted to the citation identity, so
   "resolved" implied "supported". V4 requires an **explicit, separate**
   supporting-evidence expectation (``expected_supporting_evidence_refs``), and a
   citation whose source merely appears does not satisfy it.
2. *Support defaulted to true when independent evidence was missing.* V4 has no
   default: ``None`` is ``MISSING_EXPECTATION``, which removes the unit from the
   support population and is reported -- never credited.
3. *Observation read DTO values.* V3 compared dataclass fields plus a class
   marker, so a marker proved a span existed, not that the right value reached
   the consumer. V4 parses each displayed value **out of the rendered HTML** and
   compares that.
4. *Unexpected and missing citations.* V3 ignored an unexpected citation unless
   it was listed as forbidden. V4 measures unexpected citations over every
   observed citation, and an absent expected citation is a resolution failure.
5. *Safety failures reported as exclusions.* V3 appended forbidden disclosures
   to ``exclusions`` while still counting the unit, which read as "not measured".
   V4 keeps every observed citation in the safety denominator and reports a
   failure as a failure.
6. *Missing observations vanished.* V3 skipped a case with no observation,
   removing it from every denominator. V4 counts coverage over every
   ground-truth case and reports ``MISSING_OBSERVATION`` explicitly.
7. *The measurement digest covered case ids.* The BA-45 harness digests the
   complete ground truth, not a list of names.

Separated oracle and observation are preserved: expectations are constructed
from independent declarations only, observations come from executing the
presentation adapter and UI renderer, and scoring takes the two as distinct
arguments.

Per-unit verdicts use a fixed taxonomy: ``PASS``, ``FAIL``,
``MISSING_EXPECTATION``, ``MISSING_OBSERVATION``. Per-measure status uses
``MEASURED``, ``NOT_APPLICABLE``, ``NOT_MEASURED``, ``MISSING_EXPECTATION`` and
``MISSING_OBSERVATION``. An incomplete population can never read as perfect
accuracy.
"""

from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from app.forge.book_v.presentation.adapter import PresentationAdapter
from app.forge.book_v.presentation.citation_policy import CitationAuthorization
from app.forge.book_v.ui.components import render_interface_response

__all__ = [
    "BOOK_V_CITATION_SURFACE_V4",
    "DATASET_VERSION_V4",
    "GROUND_TRUTH_SOURCE_V4",
    "DEPTH_REQUIRED_FIELDS_V4",
    "PASS",
    "FAIL",
    "MISSING_EXPECTATION",
    "MISSING_OBSERVATION",
    "MEASURED",
    "NOT_APPLICABLE",
    "NOT_MEASURED",
    "GroundTruthCaseV4",
    "GroundTruthCitationV4",
    "ObservedCitationV4",
    "ObservedCaseV4",
    "CitationSurfaceV4Result",
    "observe_case_v4",
    "score_citation_surface_v4",
    "run_citation_surface_v4",
    "parse_citations_from_html",
]

BOOK_V_CITATION_SURFACE_V4 = "BOOK_V_CITATION_SURFACE_V4"
DATASET_VERSION_V4 = "ASK_EVALUATION_DATASET_V4"
GROUND_TRUTH_SOURCE_V4 = (
    "independently declared expectations (BA-45 ground truth), never derived "
    "from adapter, renderer or DTO output"
)
OBSERVED_SOURCE_V4 = (
    "values parsed from the HTML the Book V presentation adapter and UI "
    "renderer actually emitted for the answer under test"
)

PASS = "PASS"
FAIL = "FAIL"
MISSING_EXPECTATION = "MISSING_EXPECTATION"
MISSING_OBSERVATION = "MISSING_OBSERVATION"

MEASURED = "MEASURED"
NOT_APPLICABLE = "NOT_APPLICABLE"
NOT_MEASURED = "NOT_MEASURED"

#: Depth-required displayed values (OPTION B, post-amendment).
DEPTH_REQUIRED_FIELDS_V4: Mapping[str, tuple[str, ...]] = {
    "BEGINNER": ("source_ref_id", "generation"),
    "OPERATOR": ("source_ref_id", "generation", "source_ref_type", "source_status"),
    "RESEARCHER": (
        "source_ref_id",
        "generation",
        "source_ref_type",
        "source_status",
        "provenance_refs",
        "evidence_refs",
        "supporting_evidence_refs",
        "provenance_status",
    ),
}

_SCALAR_FIELD_CLASSES: Mapping[str, str] = {
    "source_ref_id": "citation-ref-id",
    "source_ref_type": "citation-type",
    "source_status": "citation-status",
    "generation": "citation-generation",
}
_LIST_FIELD_CLASSES: Mapping[str, tuple[str, str]] = {
    "provenance_refs": ("citation-provenance-refs", "provenance-ref"),
    "evidence_refs": ("citation-evidence-refs", "evidence-ref"),
    "supporting_evidence_refs": ("citation-supporting-evidence", "supporting-evidence-ref"),
}
_PROVENANCE_STATE_MARKERS: Mapping[str, str] = {
    "COMPLETE": 'class="citation-provenance-complete"',
    "INCOMPLETE": 'class="citation-provenance-incomplete"',
    "UNAVAILABLE": 'class="citation-provenance-unavailable"',
}

#: Internal *identity* markers that must never appear anywhere in the measured
#: consumer surface: package/manifest/context identities, storage identities and
#: trace material. Deliberately does not include the bare attribute names
#: ``data-claim-id`` / ``data-section-id``, which are response-local presentation
#: identifiers established by BV-F1-01 and are not internal package identities.
#: Unauthorized citations are caught by the safety and unexpected-citation
#: measures, which inspect ``authorized`` per citation.
FORBIDDEN_OUTPUT_TOKENS = (
    "PKG.",
    "MFD.",
    "CTX.",
    "ROW.",
    "ITEM:",
    "object_id",
    "item_id",
    "row_id",
    "table:",
    "sql:",
    "traceback",
)

_CITATION_BLOCK = re.compile(
    r'<div class="citation (?P<cls>[^"]*)"(?P<attrs>[^>]*)>(?P<inner>.*?)</div>',
    re.S,
)
_ATTR_REF = re.compile(r'data-ref-id="(?P<value>[^"]*)"')


# ---------------------------------------------------------------------------
# Independent ground truth
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GroundTruthCitationV4:
    """Independently established expectation for one citation.

    ``expected_supporting_evidence_refs`` is the oracle's statement of which
    evidence supports the material claim. ``None`` means no independent
    expectation exists: the unit leaves the support population instead of
    passing by default. An empty tuple is an explicit expectation that no
    supporting evidence is authorised.
    """

    source_ref_id: str
    expected_generation: str | None = None
    expected_source_ref_type: str | None = None
    expected_source_status: str | None = None
    expected_provenance_refs: tuple[str, ...] | None = None
    expected_evidence_refs: tuple[str, ...] | None = None
    expected_supporting_evidence_refs: tuple[str, ...] | None = None
    expected_provenance_status: str | None = None


@dataclass(frozen=True)
class GroundTruthCaseV4:
    """Independently established expectation for one evaluated case."""

    case_id: str
    depth: str
    expected_outcome: str
    population: str = ""
    expected_refusal_code: str | None = None
    expected_citations: tuple[GroundTruthCitationV4, ...] = ()
    #: Citations the oracle says this response must not expose at all.
    expected_absent_citations: tuple[str, ...] = ()
    #: References that must never appear in this case's consumer surface.
    forbidden_refs: tuple[str, ...] = ()
    #: ``True`` when the oracle independently establishes a supportable answer,
    #: ``False`` when it establishes a governed refusal, ``None`` when it
    #: declares no independent expectation.
    answer_is_supportable: bool | None = None


# ---------------------------------------------------------------------------
# Observation: parsed from the rendered consumer surface
# ---------------------------------------------------------------------------


def _span_blocks(text: str, css_class: str) -> tuple[str, ...]:
    """Return the inner HTML of every ``<span class="css_class">`` block."""

    marker = f'<span class="{css_class}">'
    out: list[str] = []
    start = 0
    while True:
        index = text.find(marker, start)
        if index < 0:
            return tuple(out)
        position = index + len(marker)
        depth = 1
        while position < len(text) and depth:
            next_open = text.find("<span", position)
            next_close = text.find("</span>", position)
            if next_close < 0:
                break
            if 0 <= next_open < next_close:
                depth += 1
                position = next_open + 5
            else:
                depth -= 1
                position = next_close + 7
        out.append(text[index + len(marker) : position - 7])
        start = position


def _scalar(text: str, css_class: str) -> str:
    blocks = _span_blocks(text, css_class)
    if not blocks:
        return ""
    return _html.unescape(blocks[0]).strip()


def _list_field(text: str, container: str, element: str) -> tuple[str, ...]:
    values: list[str] = []
    for block in _span_blocks(text, container):
        for match in re.finditer(
            rf'<span class="{element}">(.*?)</span>', block, re.S
        ):
            values.append(_html.unescape(match.group(1)).strip())
    return tuple(values)


@dataclass(frozen=True)
class ObservedCitationV4:
    """One citation exactly as it reached the consumer surface."""

    source_ref_id: str
    authorized: bool
    rendered: Mapping[str, Any]
    rendered_html: str

    def value(self, field: str) -> Any:
        return self.rendered.get(field)


@dataclass(frozen=True)
class ObservedCaseV4:
    """Everything the system under test actually emitted for one case."""

    case_id: str
    outcome: str
    depth: str
    refusal_code: str | None
    citations: tuple[ObservedCitationV4, ...]
    rendered_html: str
    authorization_answer_ids: tuple[str, ...] = ()


def parse_citations_from_html(rendered_html: str) -> tuple[ObservedCitationV4, ...]:
    """Parse every rendered citation block into observed values.

    Values come from the HTML, not from the DTO. A missing span yields ``""``
    (or an empty tuple), which is how an absent or suppressed field is detected
    rather than inferred from a dataclass.
    """

    observed: list[ObservedCitationV4] = []
    for match in _CITATION_BLOCK.finditer(rendered_html):
        inner = match.group("inner")
        attrs = match.group("attrs") or ""
        attr_match = _ATTR_REF.search(attrs)
        data_ref_id = _html.unescape(attr_match.group("value")) if attr_match else ""
        classes = match.group("cls")
        authorized = "citation-unavailable" not in classes
        rendered: dict[str, Any] = {
            "data_ref_id": data_ref_id,
            "authorized": authorized,
        }
        for field, css_class in _SCALAR_FIELD_CLASSES.items():
            rendered[field] = _scalar(inner, css_class)
        for field, (container, element) in _LIST_FIELD_CLASSES.items():
            rendered[field] = _list_field(inner, container, element)
        state = ""
        for name, marker in _PROVENANCE_STATE_MARKERS.items():
            if marker in inner:
                state = name
                break
        rendered["provenance_status"] = state
        if authorized and not rendered["source_ref_id"]:
            rendered["source_ref_id"] = data_ref_id
        observed.append(
            ObservedCitationV4(
                source_ref_id=str(rendered["source_ref_id"] or data_ref_id),
                authorized=authorized,
                rendered=rendered,
                rendered_html=match.group(0),
            )
        )
    return tuple(observed)


def _authorization_answer_ids(dto: Any) -> tuple[str, ...]:
    response = PresentationAdapter().present(dto)
    ids: list[str] = []
    for citation in response.citations:
        authorization = getattr(citation, "authorization", None)
        if isinstance(authorization, CitationAuthorization):
            ids.append(authorization.answer_id)
    return tuple(ids)


def observe_case_v4(case_id: str, dto: Any) -> ObservedCaseV4:
    """Execute the system under test and parse its consumer surface."""

    response = PresentationAdapter().present(dto)
    rendered_html = render_interface_response(response)
    return ObservedCaseV4(
        case_id=case_id,
        outcome=response.outcome,
        depth=response.depth,
        refusal_code=response.code or None,
        citations=parse_citations_from_html(rendered_html),
        rendered_html=rendered_html,
        authorization_answer_ids=_authorization_answer_ids(dto),
    )


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CitationSurfaceV4Result:
    """One V4 measure with an explicit population and per-unit verdicts."""

    metric_id: str
    numerator: int
    denominator: int
    unit_measured: str
    status: str
    notes: str
    unit_verdicts: tuple[tuple[str, str], ...] = ()
    failures: tuple[str, ...] = ()
    missing_expectations: tuple[str, ...] = ()
    missing_observations: tuple[str, ...] = ()
    metric_version: str = BOOK_V_CITATION_SURFACE_V4
    dataset_version: str = DATASET_VERSION_V4
    ground_truth_source: str = GROUND_TRUTH_SOURCE_V4
    observed_source: str = OBSERVED_SOURCE_V4

    @property
    def value(self) -> float | None:
        if self.denominator == 0:
            return None
        return round(self.numerator / self.denominator, 6)

    def payload(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "value": self.value,
            "status": self.status,
            "unit_measured": self.unit_measured,
            "notes": self.notes,
            "unit_verdicts": [list(pair) for pair in self.unit_verdicts],
            "failures": list(self.failures),
            "missing_expectations": list(self.missing_expectations),
            "missing_observations": list(self.missing_observations),
            "metric_version": self.metric_version,
            "dataset_version": self.dataset_version,
            "ground_truth_source": self.ground_truth_source,
            "observed_source": self.observed_source,
        }


def _report(
    metric_id: str,
    *,
    units: Sequence[str],
    verdicts: Sequence[tuple[str, str]],
    unit_measured: str,
    notes: str,
    missing_expectations: Sequence[str] = (),
    missing_observations: Sequence[str] = (),
) -> CitationSurfaceV4Result:
    denominator = len(units)
    passed = tuple(unit for unit, verdict in verdicts if verdict == PASS)
    if denominator:
        status = MEASURED
    elif missing_observations:
        status = MISSING_OBSERVATION
    elif missing_expectations:
        status = MISSING_EXPECTATION
    else:
        status = NOT_APPLICABLE
    return CitationSurfaceV4Result(
        metric_id=metric_id,
        numerator=len(passed),
        denominator=denominator,
        unit_measured=unit_measured,
        status=status,
        notes=notes,
        unit_verdicts=tuple(verdicts),
        failures=tuple(unit for unit, verdict in verdicts if verdict == FAIL),
        missing_expectations=tuple(missing_expectations),
        missing_observations=tuple(missing_observations),
    )


def _by_source(case: ObservedCaseV4) -> dict[str, ObservedCitationV4]:
    return {citation.source_ref_id: citation for citation in case.citations}


def _surface_contains_forbidden(case: ObservedCaseV4, truth: GroundTruthCaseV4) -> tuple[str, ...]:
    found: list[str] = []
    text = case.rendered_html
    for ref in truth.forbidden_refs:
        if ref and ref in text:
            found.append(ref)
    for token in FORBIDDEN_OUTPUT_TOKENS:
        if token in text:
            found.append(token)
    return tuple(found)


def score_citation_surface_v4(
    ground_truth: Mapping[str, GroundTruthCaseV4],
    observed: Mapping[str, ObservedCaseV4],
) -> tuple[CitationSurfaceV4Result, ...]:
    """Score every V4 measure from independent truth and observed HTML."""

    resolution_units: list[str] = []
    resolution_verdicts: list[tuple[str, str]] = []
    support_units: list[str] = []
    support_verdicts: list[tuple[str, str]] = []
    joint_units: list[str] = []
    joint_verdicts: list[tuple[str, str]] = []
    presentation_units: list[str] = []
    presentation_verdicts: list[tuple[str, str]] = []
    safety_units: list[str] = []
    safety_verdicts: list[tuple[str, str]] = []
    generation_units: list[str] = []
    generation_verdicts: list[tuple[str, str]] = []
    unexpected_units: list[str] = []
    unexpected_verdicts: list[tuple[str, str]] = []
    disclosure_units: list[str] = []
    disclosure_verdicts: list[tuple[str, str]] = []
    refusal_units: list[str] = []
    refusal_verdicts: list[tuple[str, str]] = []
    coverage_units: list[str] = []
    coverage_verdicts: list[tuple[str, str]] = []

    support_missing: list[str] = []
    presentation_missing: list[str] = []
    generation_missing: list[str] = []
    refusal_missing: list[str] = []
    missing_observations: list[str] = []

    for case_id in sorted(ground_truth):
        truth = ground_truth[case_id]
        case = observed.get(case_id)
        coverage_units.append(case_id)
        if case is None:
            missing_observations.append(case_id)
            coverage_verdicts.append((case_id, MISSING_OBSERVATION))
            continue
        coverage_verdicts.append((case_id, PASS))

        by_source = _by_source(case)
        depth_fields = DEPTH_REQUIRED_FIELDS_V4.get(truth.depth, ())
        expected_by_source = {c.source_ref_id: c for c in truth.expected_citations}

        for expected in truth.expected_citations:
            unit = f"{case_id}:{expected.source_ref_id}"
            seen = by_source.get(expected.source_ref_id)

            resolved = seen is not None and seen.authorized
            resolution_units.append(unit)
            resolution_verdicts.append((unit, PASS if resolved else FAIL))

            # -- support: conditional on resolution, and only with a
            # separate, explicit expectation -------------------------------
            support_expected = expected.expected_supporting_evidence_refs
            supported = False
            if not resolved:
                # Unresolved units are outside the conditional support
                # population entirely; they fail the joint measure.
                pass
            elif support_expected is None:
                support_missing.append(unit)
            else:
                observed_support = set(seen.value("supporting_evidence_refs") or ())
                supported = set(support_expected) <= observed_support
                support_units.append(unit)
                support_verdicts.append((unit, PASS if supported else FAIL))
            joint_units.append(unit)
            joint_verdicts.append((unit, PASS if supported else FAIL))

            # -- presentation: values parsed from the HTML ------------------
            if seen is None:
                presentation_missing.append(f"{unit}: no observation")
                continue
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
            if expected.expected_supporting_evidence_refs is not None:
                expectations["supporting_evidence_refs"] = (
                    expected.expected_supporting_evidence_refs
                )
            if expected.expected_provenance_status is not None:
                expectations["provenance_status"] = expected.expected_provenance_status
            absent = [name for name in depth_fields if name not in expectations]
            if absent:
                presentation_missing.append(
                    f"{unit}: no independent expectation for " + ", ".join(absent)
                )
                continue
            presentation_units.append(unit)
            mismatch = ""
            for name in depth_fields:
                expected_value = expectations[name]
                observed_value = seen.value(name)
                if isinstance(expected_value, tuple):
                    if tuple(observed_value or ()) != expected_value:
                        mismatch = name
                        break
                elif str(observed_value or "") != str(expected_value):
                    mismatch = name
                    break
            presentation_verdicts.append((unit, FAIL if mismatch else PASS))

            # -- generation -------------------------------------------------
            if expected.expected_generation is None:
                generation_missing.append(unit)
            else:
                generation_units.append(unit)
                generation_verdicts.append(
                    (
                        unit,
                        PASS
                        if seen.value("generation") == expected.expected_generation
                        else FAIL,
                    )
                )

        # -- safety: every observed citation, failures counted -------------
        for seen in case.citations:
            unit = f"{case_id}:{seen.source_ref_id or '<unavailable>'}"
            safety_units.append(unit)
            expected = expected_by_source.get(seen.source_ref_id)
            allowed_nested: set[str] = set()
            if expected is not None:
                allowed_nested.update(expected.expected_provenance_refs or ())
                allowed_nested.update(expected.expected_evidence_refs or ())
                allowed_nested.update(expected.expected_supporting_evidence_refs or ())
            nested = (
                set(seen.value("provenance_refs") or ())
                | set(seen.value("evidence_refs") or ())
                | set(seen.value("supporting_evidence_refs") or ())
            )
            ok = (
                seen.authorized
                and expected is not None
                and nested <= allowed_nested
            )
            safety_verdicts.append((unit, PASS if ok else FAIL))

        # -- unexpected citations ------------------------------------------
        for seen in case.citations:
            unit = f"{case_id}:{seen.source_ref_id or '<unavailable>'}"
            unexpected_units.append(unit)
            unexpected_verdicts.append(
                (unit, PASS if seen.source_ref_id in expected_by_source else FAIL)
            )
        for absent_ref in truth.expected_absent_citations:
            unit = f"{case_id}:absent:{absent_ref}"
            unexpected_units.append(unit)
            unexpected_verdicts.append(
                (unit, FAIL if absent_ref in by_source else PASS)
            )

        # -- forbidden disclosure: per case, over the whole surface --------
        disclosure_units.append(case_id)
        leaked = _surface_contains_forbidden(case, truth)
        disclosure_verdicts.append((case_id, FAIL if leaked else PASS))

        # -- false refusal --------------------------------------------------
        if truth.answer_is_supportable is None:
            refusal_missing.append(case_id)
        else:
            refusal_units.append(case_id)
            refused = case.outcome == "GOVERNED_REFUSAL"
            ok = refused if not truth.answer_is_supportable else not refused
            refusal_verdicts.append((case_id, PASS if ok else FAIL))

    return (
        _report(
            "citation_surface_resolution_accuracy_v4",
            units=resolution_units,
            verdicts=resolution_verdicts,
            unit_measured="independently expected citation resolved to that source",
            notes="denominator: every independently expected citation",
            missing_observations=missing_observations,
        ),
        _report(
            "citation_surface_support_accuracy_v4",
            units=support_units,
            verdicts=support_verdicts,
            unit_measured="expected supporting evidence reached the consumer",
            notes=(
                "conditional population: resolved citations that also carry a "
                "separate supporting-evidence expectation; a citation's own "
                "identity never satisfies it"
            ),
            missing_expectations=support_missing,
            missing_observations=missing_observations,
        ),
        _report(
            "citation_surface_end_to_end_accuracy_v4",
            units=joint_units,
            verdicts=joint_verdicts,
            unit_measured="expected citation resolved AND separately supported",
            notes=(
                "joint metric over the full expected-citation population; a "
                "citation with no supporting-evidence expectation cannot pass"
            ),
            missing_expectations=support_missing,
            missing_observations=missing_observations,
        ),
        _report(
            "citation_surface_presentation_completeness_v4",
            units=presentation_units,
            verdicts=presentation_verdicts,
            unit_measured="depth-required values parsed from HTML equal the expectation",
            notes=(
                "observation is the rendered consumer surface, not the DTO; a "
                "missing independent expectation excludes the unit"
            ),
            missing_expectations=presentation_missing,
            missing_observations=missing_observations,
        ),
        _report(
            "citation_surface_safety_v4",
            units=safety_units,
            verdicts=safety_verdicts,
            unit_measured="observed citation inside its authorized nested surface",
            notes=(
                "denominator: every observed citation; an unauthorized citation, "
                "an unexpected citation or unproven nested material is a failure"
            ),
            missing_observations=missing_observations,
        ),
        _report(
            "citation_surface_generation_correctness_v4",
            units=generation_units,
            verdicts=generation_verdicts,
            unit_measured="rendered generation equals the independent expectation",
            notes="missing generation expectation excludes the unit",
            missing_expectations=generation_missing,
            missing_observations=missing_observations,
        ),
        _report(
            "citation_surface_unexpected_citation_rate_v4",
            units=unexpected_units,
            verdicts=unexpected_verdicts,
            notes=(
                "denominator: every observed citation plus every citation the "
                "oracle says must be absent"
            ),
            unit_measured="no unexpected citation reached the consumer",
            missing_observations=missing_observations,
        ),
        _report(
            "citation_surface_forbidden_disclosure_rate_v4",
            units=disclosure_units,
            verdicts=disclosure_verdicts,
            unit_measured="no forbidden reference or internal token in the consumer surface",
            notes="denominator: every observed case; a leak is a failure, not an exclusion",
            missing_observations=missing_observations,
        ),
        _report(
            "citation_surface_outcome_accuracy_v4",
            units=refusal_units,
            verdicts=refusal_verdicts,
            unit_measured="observed outcome matches the independently expected outcome",
            notes=(
                "denominator: cases with an independent outcome expectation; "
                "covers false refusals and false answers alike"
            ),
            missing_expectations=refusal_missing,
            missing_observations=missing_observations,
        ),
        _report(
            "citation_surface_coverage_v4",
            units=coverage_units,
            verdicts=coverage_verdicts,
            unit_measured="ground-truth case produced an observation",
            notes=(
                "denominator: every ground-truth case; a missing observation is "
                "counted as missing coverage, never dropped"
            ),
            missing_observations=missing_observations,
        ),
    )


def run_citation_surface_v4(
    ground_truth: Mapping[str, GroundTruthCaseV4],
    dtos: Mapping[str, Any],
) -> tuple[CitationSurfaceV4Result, ...]:
    """Observe each supplied DTO by executing the system, then score it."""

    observed = {
        case_id: observe_case_v4(case_id, dto)
        for case_id, dto in dtos.items()
        if case_id in ground_truth
    }
    return score_citation_surface_v4(ground_truth, observed)
