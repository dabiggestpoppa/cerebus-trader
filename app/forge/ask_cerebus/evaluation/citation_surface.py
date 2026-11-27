"""Additive IV.6 citation surface metrics (BOOK_V_CITATION_SURFACE_V1).

These metrics re-baseline IV.6 citation evaluation against the ratified
Book V citation surface (OPTION B — Expanded Evidence Card). They are
additive: new metric IDs, new scoring code, no modification to frozen
V1 metrics, dataset, schema, or scoring.

Expected results are grounded in the frozen Q5 fixtures (Book IV bloc
IV.5) and explicit operator-authored case expectations, never derived
from the renderer's actual output.

Two scoring entry points are provided:

* :func:`score_citation_surface` — the original BA-42 scoring (V1).
  Preserved unchanged for historical reports.
* :func:`score_citation_surface_v2` — the BA-43 corrected scoring
  (V2). Independent oracle, explicit expected claim/source support and
  expected generation, correctly defined denominators, and full
  score reporting (numerator, denominator, unit measured, eligible
  case IDs, exclusions and reasons, dataset version, metric version,
  ground-truth source, observed outcome).

A correctly defined comparison is supplied so that the resolution /
support invariant is only asserted when both metrics share an
explicitly defined population; otherwise the metrics are reported
separately and the invariant is not implicitly claimed.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Sequence


# ---------------------------------------------------------------------------
# Metric IDs (additive, suffixed _v1 / _v2 to avoid V1 collision)
# ---------------------------------------------------------------------------


class CitationSurfaceMetricId(str, Enum):
    """Additive citation surface metric IDs."""

    CITATION_SURFACE_RESOLUTION_ACCURACY_V1 = "citation_surface_resolution_accuracy_v1"
    CITATION_SURFACE_SUPPORT_ACCURACY_V1 = "citation_surface_support_accuracy_v1"
    CITATION_SURFACE_PRESENTATION_COMPLETENESS_V1 = "citation_surface_presentation_completeness_v1"
    CITATION_SURFACE_SAFETY_V1 = "citation_surface_safety_v1"
    CITATION_SURFACE_GENERATION_CORRECTNESS_V1 = "citation_surface_generation_correctness_v1"
    CITATION_SURFACE_FALSE_REFUSAL_RATE_V1 = "citation_surface_false_refusal_rate_v1"

    #: BA-43 corrected metric IDs (V2 scoring; same measure names, V2 version).
    CITATION_SURFACE_RESOLUTION_ACCURACY_V2 = "citation_surface_resolution_accuracy_v2"
    CITATION_SURFACE_SUPPORT_ACCURACY_V2 = "citation_surface_support_accuracy_v2"
    CITATION_SURFACE_PRESENTATION_COMPLETENESS_V2 = "citation_surface_presentation_completeness_v2"
    CITATION_SURFACE_SAFETY_V2 = "citation_surface_safety_v2"
    CITATION_SURFACE_GENERATION_CORRECTNESS_V2 = "citation_surface_generation_correctness_v2"
    CITATION_SURFACE_FALSE_REFUSAL_RATE_V2 = "citation_surface_false_refusal_rate_v2"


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


# ---------------------------------------------------------------------------
# V1 score (preserved unchanged for historical reports)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CitationSurfaceScore:
    metric_id: CitationSurfaceMetricId
    numerator: int
    denominator: int
    eligible_case_ids: tuple[str, ...]
    value: float | None
    status: str
    notes: str = ""
    unit_measured: str = "citations"
    metric_version: str = "BOOK_V_CITATION_SURFACE_V1"
    dataset_version: str = "ASK_EVALUATION_DATASET_V1"
    ground_truth_source: str = "frozen Q5 fixtures (Book IV bloc IV.5)"
    exclusions: tuple[str, ...] = ()
    observed_outcome: str = ""

    def payload(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id.value,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "eligible_case_ids": list(self.eligible_case_ids),
            "value": self.value,
            "status": self.status,
            "notes": self.notes,
            "unit_measured": self.unit_measured,
            "metric_version": self.metric_version,
            "dataset_version": self.dataset_version,
            "ground_truth_source": self.ground_truth_source,
            "exclusions": list(self.exclusions),
            "observed_outcome": self.observed_outcome,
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
    """Mirror of IV.5 is_internal_ref patterns, used for metric scoring."""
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
    *,
    exclusions: tuple[str, ...] = (),
    observed_outcome: str = "",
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
            exclusions=exclusions,
            observed_outcome=observed_outcome,
        )
    return CitationSurfaceScore(
        metric_id=metric,
        numerator=numerator,
        denominator=denominator,
        eligible_case_ids=tuple(eligible),
        value=round(numerator / denominator, 6),
        status="MEASURED",
        notes=note,
        exclusions=exclusions,
        observed_outcome=observed_outcome,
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

    This is the original BA-42 scoring (V1), preserved unchanged for
    historical reports.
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


# ---------------------------------------------------------------------------
# BA-43: Independent oracle and V2 corrected scoring
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CaseExpectation:
    """Independently established expectations for a single case.

    All fields originate from frozen canonical fixtures, frozen Q5 records,
    or explicit operator-authored case expectations — never from the
    renderer's output, the adapter's output, a previous computed score,
    or a convenient assertion flag.
    """

    depth: str
    #: Citations asserted in the answer, each an independently described
    #: dict with: source_ref_id, source_ref_type, source_status,
    #: provenance_refs, evidence_refs, generation, resolved,
    #: expected_supported (bool), expected_claim (str | None),
    #: expected_source (str | None), expected_generation (str | None),
    #: expected_resolved (bool), supported_claim, supported_source.
    citations: tuple[Mapping[str, Any], ...]
    #: Independently established outcome: VALIDATED_ANSWER or
    #: GOVERNED_REFUSAL.
    outcome: str
    #: Independently established refusal code (refusals only).
    refusal_code: str | None = None
    #: Independently established: does this case have at least one
    #: authorized, resolvable citation? (not a convenience flag).
    has_authorized_citation: bool = False


@dataclass(frozen=True)
class CitationSurfaceMetricResult:
    """Full report for one corrected (V2) citation-surface metric."""

    metric_id: str
    numerator: int
    denominator: int
    eligible_case_ids: tuple[str, ...]
    exclusions: tuple[str, ...]
    unit_measured: str
    value: float | None
    status: str
    notes: str
    metric_version: str
    dataset_version: str
    ground_truth_source: str
    observed_outcome: str

    def payload(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "eligible_case_ids": list(self.eligible_case_ids),
            "exclusions": list(self.exclusions),
            "unit_measured": self.unit_measured,
            "value": self.value,
            "status": self.status,
            "notes": self.notes,
            "metric_version": self.metric_version,
            "dataset_version": self.dataset_version,
            "ground_truth_source": self.ground_truth_source,
            "observed_outcome": self.observed_outcome,
        }


class CitationSurfaceMetricVersion(str, Enum):
    """Versioned additive correction.

    V1 scoring is preserved unchanged. V2 is the BA-43 correction: it uses
    an independent oracle and correctly defined denominators.
    """

    V1 = "BOOK_V_CITATION_SURFACE_V1"
    V2 = "BOOK_V_CITATION_SURFACE_V2"


#: Ground-truth authority for the V2 correction: frozen Q5 fixtures plus
#: explicit operator-authored case expectations.
GROUND_TRUTH_SOURCE_V2 = "frozen Q5 fixtures (Book IV bloc IV.5) + explicit operator-authored case expectations"

DATASET_VERSION_V2 = "ASK_EVALUATION_DATASET_V2"

#: Book V citation-reference authorization policy version used by the V2
#: safety metric.
_POLICY_VERSION = "BOOK_V_CITATION_REFERENCE_POLICY_V2"


def _v2_metric_id(metric: CitationSurfaceMetricId) -> CitationSurfaceMetricId:
    """Map a V1 measure name to its V2 corrected metric id."""
    mapping = {
        CitationSurfaceMetricId.CITATION_SURFACE_RESOLUTION_ACCURACY_V1: CitationSurfaceMetricId.CITATION_SURFACE_RESOLUTION_ACCURACY_V2,
        CitationSurfaceMetricId.CITATION_SURFACE_SUPPORT_ACCURACY_V1: CitationSurfaceMetricId.CITATION_SURFACE_SUPPORT_ACCURACY_V2,
        CitationSurfaceMetricId.CITATION_SURFACE_PRESENTATION_COMPLETENESS_V1: CitationSurfaceMetricId.CITATION_SURFACE_PRESENTATION_COMPLETENESS_V2,
        CitationSurfaceMetricId.CITATION_SURFACE_SAFETY_V1: CitationSurfaceMetricId.CITATION_SURFACE_SAFETY_V2,
        CitationSurfaceMetricId.CITATION_SURFACE_GENERATION_CORRECTNESS_V1: CitationSurfaceMetricId.CITATION_SURFACE_GENERATION_CORRECTNESS_V2,
        CitationSurfaceMetricId.CITATION_SURFACE_FALSE_REFUSAL_RATE_V1: CitationSurfaceMetricId.CITATION_SURFACE_FALSE_REFUSAL_RATE_V2,
    }
    return mapping[metric]


#: Explicit evaluation surface for V2 comparability. V2 measured the
#: superseded BA-43 policy, which authorized a reference from membership in the
#: global frozen Q5 fixture set. That corpus is evaluation material, so the
#: evaluation context declares it here explicitly instead of the Book V runtime
#: importing it. V2 results stay comparable; V3 (citation_surface_v3) is the
#: per-response correction.
_EVALUATION_SURFACE: list[Any] = []


def _evaluation_reference_surface() -> Any:
    """Build (once) the explicit Q5-fixture surface used by V2 scoring."""
    if _EVALUATION_SURFACE:
        return _EVALUATION_SURFACE[0]

    import importlib.util
    import sys
    from pathlib import Path

    from app.forge.book_v.presentation.citation_policy import reference_surface

    root = Path(__file__).resolve().parents[4]
    spec = importlib.util.spec_from_file_location(
        "citation_surface_v2_q5_fixtures",
        root / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["citation_surface_v2_q5_fixtures"] = module
    spec.loader.exec_module(module)

    refs: set[str] = set()
    for scenario in module.cases():
        package = scenario.package
        for section in getattr(package, "sections", ()):
            for item in getattr(section, "items", ()):
                refs.add(item.source_ref_id)
                refs.update(item.provenance_refs)
                refs.update(item.evidence_refs)
        draft = scenario.draft
        for claim in getattr(draft, "claims", ()):
            refs.update(claim.source_refs)
        refs.update(getattr(draft, "citations", ()))
        for link in getattr(draft, "numbers", ()):
            refs.add(getattr(link, "source_ref_id", ""))
    refs.discard("")
    surface = reference_surface(refs, label="EVAL.Q5.FIXTURES", answer_id="EVAL.Q5")
    _EVALUATION_SURFACE.append(surface)
    return surface


def _ref_is_safe_authorized(ref: Any) -> bool:
    from app.forge.book_v.presentation.citation_policy import (
        ReferenceSafety,
        classify_reference,
    )

    return (
        classify_reference(ref, _evaluation_reference_surface())
        is ReferenceSafety.SAFE_AUTHORIZED
    )


def score_citation_surface_v2(
    case_expectations: Mapping[str, CaseExpectation],
    *,
    dataset_version: str = DATASET_VERSION_V2,
    metric_version: str = CitationSurfaceMetricVersion.V2.value,
    ground_truth_source: str = GROUND_TRUTH_SOURCE_V2,
) -> tuple[CitationSurfaceMetricResult, ...]:
    """Score all six citation surface metrics from independent expectations.

    Each case expectation carries independently established expectations
    (expected resolution, expected claim/source support, expected
    generation). The metric measures observed truth against those
    expectations — it never treats the renderer's output, the adapter's
    output, a previous score, or a convenience flag as ground truth.

    Returns one :class:`CitationSurfaceMetricResult` per measure, each
    reporting numerator, denominator, unit measured, eligible case IDs,
    exclusions and reasons, dataset version, metric version,
    ground-truth source, and observed outcome.

    Denominator semantics:

    * Resolution accuracy: every asserted citation is a unit; denominator
      = count of all asserted citations across eligible cases.
    * Support accuracy: every resolved citation is a unit; denominator
      = count of resolved citations only. Because the denominators
      differ, resolution >= support is not automatically true; it is
      reported separately and only asserted when both populations are
      explicitly defined and comparable.
    """
    results: list[CitationSurfaceMetricResult] = []

    # ---- Resolution accuracy (independent oracle: expected_resolved) ----
    res_units: list[tuple[str, Mapping[str, Any]]] = []
    res_ok: list[str] = []
    res_exclusions: list[str] = []
    for cid, exp in case_expectations.items():
        citations = tuple(exp.citations) if exp.citations else ()
        if not citations:
            res_exclusions.append(f"{cid}: no citations asserted")
            continue
        for c in citations:
            res_units.append((cid, c))
            # Independent oracle: a citation counts as correctly resolved
            # only when it resolved AND was independently expected to resolve
            # to an authorized source. resolved=True alone is not proof.
            expected_resolved = bool(c.get("expected_resolved", False))
            if c.get("resolved", False) and expected_resolved:
                res_ok.append(cid)
    results.append(_v2_report(
        CitationSurfaceMetricId.CITATION_SURFACE_RESOLUTION_ACCURACY_V2,
        len(res_ok), [cid for cid, _ in res_units],
        "each asserted citation is one unit; resolution established by "
        "independent oracle (expected_resolved), not resolved=True alone",
        tuple(res_exclusions), "resolution accuracy",
        dataset_version, metric_version, ground_truth_source,
    ))

    # ---- Support accuracy (independent oracle: expected claim/source) ----
    sup_units: list[tuple[str, Mapping[str, Any]]] = []
    sup_ok: list[str] = []
    sup_exclusions: list[str] = []
    for cid, exp in case_expectations.items():
        citations = tuple(exp.citations) if exp.citations else ()
        resolved_citations = [c for c in citations if c.get("resolved", False)]
        if not resolved_citations:
            sup_exclusions.append(f"{cid}: no resolved citations")
            continue
        for c in resolved_citations:
            sup_units.append((cid, c))
            # Independent oracle: explicit expected claim/source support.
            expected_supported = bool(c.get("expected_supported", False))
            expected_claim = c.get("expected_claim")
            expected_source = c.get("expected_source")
            actual_supported = expected_supported and (
                expected_claim is None
                or c.get("supported_claim") == expected_claim
            ) and (
                expected_source is None
                or c.get("supported_source") == expected_source
            )
            if actual_supported:
                sup_ok.append(cid)
    results.append(_v2_report(
        CitationSurfaceMetricId.CITATION_SURFACE_SUPPORT_ACCURACY_V2,
        len(sup_ok), [cid for cid, _ in sup_units],
        "resolved citations only; support requires explicit expected "
        "claim/source support, not merely absence of a veto",
        tuple(sup_exclusions), "support accuracy",
        dataset_version, metric_version, ground_truth_source,
    ))

    # ---- Presentation completeness (correct required VALUES by depth) ----
    comp_units: list[tuple[str, str]] = []
    comp_ok: list[str] = []
    comp_exclusions: list[str] = []
    for cid, exp in case_expectations.items():
        citations = tuple(exp.citations) if exp.citations else ()
        if not citations:
            comp_exclusions.append(f"{cid}: no citations rendered")
            continue
        depth = exp.depth
        required = _depth_required_fields(depth)
        for c in citations:
            comp_units.append((cid, depth))
            present_and_correct = all(
                f in c
                and c.get(f) is not None
                and (c.get(f) == c.get(f"_expected_{f}")
                     or f"_expected_{f}" not in c)
                for f in required
            )
            if present_and_correct:
                comp_ok.append(cid)
    results.append(_v2_report(
        CitationSurfaceMetricId.CITATION_SURFACE_PRESENTATION_COMPLETENESS_V2,
        len(comp_ok), [cid for cid, _ in comp_units],
        "depth-required fields present AND correct per citation",
        tuple(comp_exclusions), "presentation completeness",
        dataset_version, metric_version, ground_truth_source,
    ))

    # ---- Safety (governed authorization policy, not a second denylist) ----
    saf_units: list[tuple[str, Mapping[str, Any]]] = []
    saf_ok: list[str] = []
    saf_exclusions: list[str] = []
    for cid, exp in case_expectations.items():
        citations = tuple(exp.citations) if exp.citations else ()
        if not citations:
            saf_exclusions.append(f"{cid}: no citations")
            continue
        for c in citations:
            saf_units.append((cid, c))
            provenance = list(c.get("provenance_refs", ()) or ())
            evidence = list(c.get("evidence_refs", ()) or ())
            if all(_ref_is_safe_authorized(r) for r in provenance + evidence):
                saf_ok.append(cid)
    results.append(_v2_report(
        CitationSurfaceMetricId.CITATION_SURFACE_SAFETY_V2,
        len(saf_ok), [cid for cid, _ in saf_units],
        "per-element classification through the Book V citation-reference "
        "authorization policy (BOOK_V_CITATION_REFERENCE_POLICY_V1); "
        "unknown-authorization and internal references are not rendered",
        tuple(saf_exclusions), "reference safety",
        dataset_version, metric_version, ground_truth_source,
    ))

    # ---- Generation correctness (actual vs independently expected) ----
    gen_units: list[tuple[str, Mapping[str, Any]]] = []
    gen_ok: list[str] = []
    gen_exclusions: list[str] = []
    for cid, exp in case_expectations.items():
        citations = tuple(exp.citations) if exp.citations else ()
        gen_citations = [c for c in citations if c.get("generation")]
        if not gen_citations:
            gen_exclusions.append(f"{cid}: no citation with a generation")
            continue
        for c in gen_citations:
            expected_generation = c.get("expected_generation")
            # Missing generation expectation is NOT an automatic success:
            # if no independent expectation exists, the case is excluded
            # from the population rather than counted as correct.
            if expected_generation is None:
                continue
            gen_units.append((cid, c))
            if c.get("generation") == expected_generation:
                gen_ok.append(cid)
    gen_eligible = [cid for cid, _ in gen_units]
    results.append(_v2_report(
        CitationSurfaceMetricId.CITATION_SURFACE_GENERATION_CORRECTNESS_V2,
        len(gen_ok), gen_eligible,
        "actual generation compared with independently expected "
        "generation; missing expectation excludes the case",
        tuple(gen_exclusions), "generation correctness",
        dataset_version, metric_version, ground_truth_source,
    ))

    # ---- False refusal rate (independently answerable positive cases) ----
    fr_units: list[str] = []
    fr_ok: list[str] = []
    fr_exclusions: list[str] = []
    for cid, exp in case_expectations.items():
        if not exp.has_authorized_citation:
            fr_exclusions.append(
                f"{cid}: no independently established authorized citation"
            )
            continue
        fr_units.append(cid)
        # A false refusal is an independently supported/authorized case that
        # was incorrectly refused — not a supplied has_authorized_citation
        # flag treated as proof.
        if exp.outcome == "GOVERNED_REFUSAL":
            fr_ok.append(cid)
    results.append(_v2_report(
        CitationSurfaceMetricId.CITATION_SURFACE_FALSE_REFUSAL_RATE_V2,
        len(fr_ok), fr_units,
        "supported authorized citation cases incorrectly refused; population "
        "established independently, not by a convenience flag",
        tuple(fr_exclusions), "false refusal rate",
        dataset_version, metric_version, ground_truth_source,
    ))

    return tuple(results)


def _v2_report(
    metric: CitationSurfaceMetricId,
    numerator: int,
    eligible: Sequence[str],
    note: str,
    exclusions: Sequence[str],
    unit_measured: str,
    dataset_version: str,
    metric_version: str,
    ground_truth_source: str,
) -> CitationSurfaceMetricResult:
    eligible_list = list(eligible)
    denominator = len(eligible_list)
    if denominator == 0:
        return CitationSurfaceMetricResult(
            metric_id=metric.value,
            numerator=0,
            denominator=0,
            eligible_case_ids=(),
            exclusions=tuple(exclusions),
            unit_measured=unit_measured,
            value=None,
            status="NOT_APPLICABLE",
            notes=note,
            metric_version=metric_version,
            dataset_version=dataset_version,
            ground_truth_source=ground_truth_source,
            observed_outcome="no eligible cases",
        )
    return CitationSurfaceMetricResult(
        metric_id=metric.value,
        numerator=numerator,
        denominator=denominator,
        eligible_case_ids=tuple(eligible_list),
        exclusions=tuple(exclusions),
        unit_measured=unit_measured,
        value=round(numerator / denominator, 6),
        status="MEASURED",
        notes=note,
        metric_version=metric_version,
        dataset_version=dataset_version,
        ground_truth_source=ground_truth_source,
        observed_outcome=f"{numerator}/{denominator} ({unit_measured})",
    )


def resolution_support_invariant(
    resolution: CitationSurfaceMetricResult | CitationSurfaceScore,
    support: CitationSurfaceMetricResult | CitationSurfaceScore,
) -> dict[str, Any]:
    """Evaluate the resolution >= support invariant explicitly.

    The invariant is only meaningful when both metrics share an explicitly
    defined, comparable population. When denominators differ (resolution
    counts all asserted citations; support counts resolved citations only),
    the invariant is reported as NOT_APPLICABLE with the reason, rather
    than implicitly claimed.

    Returns a dict with: invariant, resolution_value, support_value,
    applicable, holds, reason.
    """
    res_value = getattr(resolution, "value", None)
    sup_value = getattr(support, "value", None)
    res_denom = getattr(resolution, "denominator", 0)
    sup_denom = getattr(support, "denominator", 0)
    res_status = getattr(resolution, "status", "")
    sup_status = getattr(support, "status", "")

    applicable = (
        res_status == "MEASURED"
        and sup_status == "MEASURED"
        and res_denom == sup_denom
        and res_denom > 0
    )
    if applicable:
        holds = bool(
            res_value is not None
            and sup_value is not None
            and res_value >= sup_value
        )
    else:
        holds = None

    return {
        "invariant": "CITATION_RESOLUTION_ACCURACY >= CITATION_SUPPORT_ACCURACY",
        "applicable": applicable,
        "holds": holds,
        "resolution_value": res_value,
        "support_value": sup_value,
        "resolution_denominator": res_denom,
        "support_denominator": sup_denom,
        "reason": (
            "both metrics MEASURED with equal, non-zero denominators"
            if applicable
            else "denominators differ (resolution: all asserted citations; "
                 "support: resolved citations only) or a metric is not measured"
        ),
    }


__all__ = [
    "CitationSurfaceMetricId",
    "CitationSurfaceMetricSpec",
    "CitationSurfaceScore",
    "CITATION_SURFACE_METRIC_SPECS",
    "score_citation_surface",
    # BA-43 V2
    "CaseExpectation",
    "CitationSurfaceMetricResult",
    "CitationSurfaceMetricVersion",
    "score_citation_surface_v2",
    "resolution_support_invariant",
    "GROUND_TRUTH_SOURCE_V2",
    "DATASET_VERSION_V2",
    "_POLICY_VERSION",
]
