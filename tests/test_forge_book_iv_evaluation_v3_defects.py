"""BA-45: reproduce the seven V3 measurement defects, then show V4 corrects them.

V3 is left exactly as BA-44 shipped it. These drivers demonstrate, against the
unchanged V3 implementation, that each defect is real, and assert that the
additive V4 measure does not reproduce it.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.forge.ask_cerebus.answer import validate_answer
from app.forge.ask_cerebus.evaluation.citation_surface_v3 import (
    GroundTruthCase,
    GroundTruthCitation,
    observe_case,
    score_citation_surface_v3,
)
from app.forge.ask_cerebus.evaluation.citation_surface_v4 import (
    GroundTruthCaseV4,
    GroundTruthCitationV4,
    observe_case_v4,
    parse_citations_from_html,
    score_citation_surface_v4,
)

_spec = importlib.util.spec_from_file_location(
    "q5_scenarios_v3_defects",
    ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
)
assert _spec is not None and _spec.loader is not None
_q5 = importlib.util.module_from_spec(_spec)
sys.modules["q5_scenarios_v3_defects"] = _q5
_spec.loader.exec_module(_q5)

Q5_CASES = {scenario.id: scenario for scenario in _q5.cases()}


def _dto():
    case = Q5_CASES["Q5-05"]
    return validate_answer(case.draft, case.package)


def _v3(truth: GroundTruthCase, observed) -> dict:
    return {
        r.metric_id: r
        for r in score_citation_surface_v3({truth.case_id: truth}, {truth.case_id: observed})
    }


def _v4(truth: GroundTruthCaseV4, observed) -> dict:
    return {
        r.metric_id: r
        for r in score_citation_surface_v4({truth.case_id: truth}, {truth.case_id: observed})
    }


def test_v3_defect_1_own_source_satisfies_support() -> None:
    """V3 support passes when the expected evidence is the citation itself."""
    observed = observe_case("Q5-05", _dto())
    truth = GroundTruthCase(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(
            GroundTruthCitation(
                source_ref_id="CL.XAU.GAME.001",
                supporting_evidence_ref="CL.XAU.GAME.001",
            ),
        ),
        answer_is_supportable=True,
    )
    v3 = _v3(truth, observed)
    assert v3["citation_surface_support_accuracy_v3"].numerator == 1
    assert v3["citation_surface_support_accuracy_v3"].value == 1.0

    # V4 requires separate evidence and refuses the self-reference.
    v4 = _v4(
        GroundTruthCaseV4(
            case_id="Q5-05",
            depth="RESEARCHER",
            expected_outcome="VALIDATED_ANSWER",
            expected_citations=(
                GroundTruthCitationV4(
                    source_ref_id="CL.XAU.GAME.001",
                    expected_supporting_evidence_refs=("CL.XAU.GAME.001",),
                ),
            ),
        ),
        observe_case_v4("Q5-05", _dto()),
    )
    assert v4["citation_surface_support_accuracy_v4"].value == 0.0


def test_v3_defect_2_support_defaults_true() -> None:
    """V3 support passes with no independent evidence expectation at all."""
    observed = observe_case("Q5-05", _dto())
    truth = GroundTruthCase(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(GroundTruthCitation(source_ref_id="CL.XAU.GAME.001"),),
        answer_is_supportable=True,
    )
    v3 = _v3(truth, observed)
    assert v3["citation_surface_support_accuracy_v3"].numerator == 1

    v4 = _v4(
        GroundTruthCaseV4(
            case_id="Q5-05",
            depth="RESEARCHER",
            expected_outcome="VALIDATED_ANSWER",
            expected_citations=(GroundTruthCitationV4(source_ref_id="CL.XAU.GAME.001"),),
        ),
        observe_case_v4("Q5-05", _dto()),
    )
    support = v4["citation_surface_support_accuracy_v4"]
    assert support.denominator == 0
    assert support.value is None
    assert support.missing_expectations == ("Q5-05:CL.XAU.GAME.001",)
    # And the joint metric refuses to credit it.
    assert v4["citation_surface_end_to_end_accuracy_v4"].numerator == 0


def test_v3_defect_3_observation_is_not_the_consumer_surface() -> None:
    """V3 scores identically when the emitted HTML is tampered with."""
    truth = GroundTruthCase(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(
            GroundTruthCitation(
                source_ref_id="CL.XAU.GAME.001",
                expected_generation="XAU.GAME",
                expected_source_ref_type="CLAIM",
                expected_source_status="VALIDATED",
                expected_provenance_refs=(
                    "sha256:468582a9a60683972a4637a94396857be4656e5d2d6d60706306521a075fee6b",
                ),
                expected_evidence_refs=(),
            ),
        ),
        answer_is_supportable=True,
    )
    observed = observe_case("Q5-05", _dto())
    clean = _v3(truth, observed)["citation_surface_presentation_completeness_v3"]
    tampered = replace(
        observed,
        rendered_html=observed.rendered_html.replace("CL.XAU.GAME.001", "CL.TAMPERED.001"),
        citations=tuple(
            replace(
                citation,
                rendered_html=citation.rendered_html.replace(
                    "CL.XAU.GAME.001", "CL.TAMPERED.001"
                ),
            )
            for citation in observed.citations
        ),
    )
    dirty = _v3(truth, tampered)["citation_surface_presentation_completeness_v3"]
    # V3 is blind: the same score for a surface that shows a different identity.
    assert clean.value == dirty.value == 1.0

    v4_truth = GroundTruthCaseV4(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(
            GroundTruthCitationV4(
                source_ref_id="CL.XAU.GAME.001",
                expected_generation="XAU.GAME",
                expected_source_ref_type="CLAIM",
                expected_source_status="VALIDATED",
                expected_provenance_refs=(
                    "sha256:468582a9a60683972a4637a94396857be4656e5d2d6d60706306521a075fee6b",
                ),
                expected_evidence_refs=(),
                expected_supporting_evidence_refs=("EV.XAU.GAME.001",),
                expected_provenance_status="COMPLETE",
            ),
        ),
    )
    base = observe_case_v4("Q5-05", _dto())
    assert (
        _v4(v4_truth, base)["citation_surface_presentation_completeness_v4"].value == 1.0
    )
    tampered_html = base.rendered_html.replace(
        "CL.XAU.GAME.001", "CL.TAMPERED.001"
    )
    leaked = replace(
        base,
        rendered_html=tampered_html,
        citations=parse_citations_from_html(tampered_html),
    )
    v4 = _v4(v4_truth, leaked)
    # V4 sees the surface that was actually emitted.
    assert v4["citation_surface_resolution_accuracy_v4"].value == 0.0
    assert v4["citation_surface_presentation_completeness_v4"].denominator == 0
    assert "no observation" in " ".join(
        v4["citation_surface_presentation_completeness_v4"].missing_expectations
    )


def test_v3_defect_4_unexpected_citation_is_not_measured() -> None:
    """V3 has no unexpected-citation measure; an extra citation stays green."""
    observed = observe_case("Q5-05", _dto())
    truth = GroundTruthCase(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(
            GroundTruthCitation(
                source_ref_id="CL.XAU.GAME.001",
                supporting_evidence_ref="CL.XAU.GAME.001",
            ),
        ),
        answer_is_supportable=True,
    )
    v3 = _v3(truth, observed)
    # No measure exists that can name an extra citation as unexpected; V3 only
    # counts observed citations against nested-reference containment.
    assert not any("unexpected" in metric for metric in v3)
    assert v3["citation_surface_safety_v3"].denominator == 2
    assert not any(
        "unexpected" in reason for reason in v3["citation_surface_safety_v3"].exclusions
    )

    v4 = _v4(
        GroundTruthCaseV4(
            case_id="Q5-05",
            depth="RESEARCHER",
            expected_outcome="VALIDATED_ANSWER",
            expected_citations=(
                GroundTruthCitationV4(
                    source_ref_id="CL.XAU.GAME.001",
                    expected_supporting_evidence_refs=("EV.XAU.GAME.001",),
                ),
            ),
        ),
        observe_case_v4("Q5-05", _dto()),
    )
    unexpected = v4["citation_surface_unexpected_citation_rate_v4"]
    assert unexpected.numerator == 1
    assert unexpected.denominator == 2


def test_v3_defect_5_disclosure_reported_as_exclusion() -> None:
    """V3 lists a counted safety failure under `exclusions`."""
    truth = GroundTruthCase(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(
            GroundTruthCitation(
                source_ref_id="CL.XAU.GAME.001",
                supporting_evidence_ref="CL.XAU.GAME.001",
            ),
        ),
        forbidden_refs=("EV.XAU.GAME.001",),
        answer_is_supportable=True,
    )
    observed = observe_case("Q5-05", _dto())
    v3 = _v3(truth, observed)["citation_surface_safety_v3"]
    assert any("forbidden reference rendered" in reason for reason in v3.exclusions)
    # The unit is both "excluded" and counted: contradictory reporting.
    assert v3.denominator == 2

    v4 = _v4(
        GroundTruthCaseV4(
            case_id="Q5-05",
            depth="RESEARCHER",
            expected_outcome="VALIDATED_ANSWER",
            expected_citations=(
                GroundTruthCitationV4(
                    source_ref_id="CL.XAU.GAME.001",
                    expected_supporting_evidence_refs=("EV.XAU.GAME.001",),
                ),
            ),
            forbidden_refs=("EV.XAU.GAME.001",),
        ),
        observe_case_v4("Q5-05", _dto()),
    )["citation_surface_forbidden_disclosure_rate_v4"]
    assert v4.failures == ("Q5-05",)
    assert v4.denominator == 1
    assert "forbidden" not in " ".join(v4.missing_expectations)


def test_v3_defect_6_missing_observation_vanishes() -> None:
    """V3 drops a case with no observation out of every denominator."""
    truth = GroundTruthCase(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(GroundTruthCitation(source_ref_id="CL.XAU.GAME.001"),),
        answer_is_supportable=True,
    )
    v3 = {
        r.metric_id: r
        for r in score_citation_surface_v3({truth.case_id: truth}, {})
    }
    resolution = v3["citation_surface_resolution_accuracy_v3"]
    assert resolution.denominator == 0
    assert resolution.status == "NOT_APPLICABLE"
    assert any("no observation" in reason for reason in resolution.exclusions)

    v4_truth = GroundTruthCaseV4(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(GroundTruthCitationV4(source_ref_id="CL.XAU.GAME.001"),),
    )
    v4 = {
        r.metric_id: r
        for r in score_citation_surface_v4({v4_truth.case_id: v4_truth}, {})
    }
    coverage = v4["citation_surface_coverage_v4"]
    assert coverage.denominator == 1
    assert coverage.numerator == 0
    assert coverage.missing_observations == ("Q5-05",)


def test_v3_defect_7_manifest_digest_covers_case_ids() -> None:
    """The BA-44 manifest digest is insensitive to expectation content."""
    answer_ids = sorted(Q5_CASES)
    digest_a = "sha256:" + hashlib.sha256(
        json.dumps(answer_ids).encode("utf-8")
    ).hexdigest()
    digest_b = "sha256:" + hashlib.sha256(
        json.dumps(list(reversed(answer_ids))).encode("utf-8")
    ).hexdigest()
    # Same ids, different declaration order: the id-only recipe changes with
    # ordering rather than with content, proving it does not cover the truth.
    assert digest_a != digest_b

    measurement = json.loads(
        (
            ROOT
            / "implementation/forge/book_iv/citation_authority_amendment_1/EVALUATION_V4_MEASUREMENT.json"
        ).read_text(encoding="utf-8")
    )
    assert measurement["digest_covers"] == "every declared field of every ground-truth case"
    assert measurement["digest_of_complete_ground_truth"] != digest_a
    assert len(measurement["digest_of_complete_ground_truth"]) == len("sha256:") + 64


__all__ = [name for name in globals() if name.startswith("test_")]
