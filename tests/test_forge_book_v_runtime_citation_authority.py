"""BA-44 acceptance drivers: Book V runtime citation authority.

Each driver is named for the BA-44 required acceptance item it proves. No
skips, no xfails, no placeholders, no assertion-free drivers.

The Q5 fixtures are loaded here as *test* material only (BA-44 Phase 2): the
Book V runtime must not import them, which
``test_bv_auth_no_runtime_q5_fixture_import`` verifies.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app.forge.ask_cerebus.answer import validate_answer
from app.forge.ask_cerebus.answer.enums import (
    AnswerDepth,
    AnswerOutcome,
    AnswerRefusalCode,
    SectionId,
)
from app.forge.ask_cerebus.answer.schema import (
    AnswerClaim,
    CitationRef,
    FinalResponseRecord,
    ValidatedAnswer,
)
from app.forge.ask_cerebus.answer.versions import (
    ANSWER_RECORD_V1,
    ANSWER_SECTION_SCHEMA_V1,
    ASK_ANSWER_CONTRACT_V1,
    VALIDATOR_SET_V1,
)
from app.forge.ask_cerebus.evaluation.citation_surface_v3 import (
    NOT_APPLICABLE,
    GroundTruthCase,
    GroundTruthCitation,
    observe_case,
    score_citation_surface_v3,
)
from app.forge.book_v.presentation.adapter import PresentationAdapter
from app.forge.book_v.presentation.citation_policy import (
    ReferenceSafety,
    answer_reference_surface,
    authorize_citation,
    classify_reference,
)
from app.forge.book_v.presentation.model import BookVCitation
from app.forge.book_v.ui.components import render_citation, render_interface_response

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    "q5_scenarios_ba44",
    ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
)
assert _spec is not None and _spec.loader is not None
_q5 = importlib.util.module_from_spec(_spec)
sys.modules["q5_scenarios_ba44"] = _q5
_spec.loader.exec_module(_q5)

Q5_CASES = {scenario.id: scenario for scenario in _q5.cases()}
ADAPTER = PresentationAdapter()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _present(case_id: str):
    case = Q5_CASES[case_id]
    return ADAPTER.present(validate_answer(case.draft, case.package))


def _record(*, depth: str, answer_id: str = "ANS." + "0" * 32) -> FinalResponseRecord:
    return FinalResponseRecord(
        record_version=ANSWER_RECORD_V1,
        outcome=AnswerOutcome.VALIDATED_ANSWER,
        answer_id=answer_id,
        answer_contract_version=ASK_ANSWER_CONTRACT_V1,
        answer_schema_version=ANSWER_SECTION_SCHEMA_V1,
        validator_set_version=VALIDATOR_SET_V1,
        depth=depth,
        package_id="PKG." + "0" * 32,
        manifest_id="MFD." + "0" * 64,
        query_plan_id="QP.BA44",
        route_id="ROUTE.BA44",
        route_policy_version="POL.V1",
        prompt_id="PROMPT.BA44",
        prompt_version="V1",
        provider="fake",
        model="fake-model-1",
        as_of="",
    )


def _answer(
    citations: tuple[CitationRef, ...],
    *,
    identity_refs: tuple[tuple[str, str], ...] = (),
    depth: AnswerDepth = AnswerDepth.RESEARCHER,
    answer_id: str = "ANS." + "0" * 32,
) -> ValidatedAnswer:
    """Validated answer declaring ``identity_refs`` as (ref, generation) pairs."""
    claims = tuple(
        AnswerClaim(
            claim_id=f"CLM.{index:02d}",
            text="Authorized context for BA-44 acceptance.",
            section_id=SectionId.MODEL_LAYER,
            epistemic_label="CANONICAL",
            layer="L2",
            generation=generation,
            source_refs=(ref,),
        )
        for index, (ref, generation) in enumerate(identity_refs)
    )
    return ValidatedAnswer(
        answer_id=answer_id,
        depth=depth,
        sections=(),
        claims=claims,
        citations=tuple(citations),
        numbers=(),
        limitations=(),
        as_of="",
        record=_record(depth=depth.value, answer_id=answer_id),
    )


def _citation(
    source_ref_id: str = "CL.XAU.GAME.001",
    *,
    provenance_refs: tuple[str, ...] = (),
    evidence_refs: tuple[str, ...] = (),
    generation: str = "XAU.GAME",
) -> CitationRef:
    return CitationRef(
        source_ref_id=source_ref_id,
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=provenance_refs,
        evidence_refs=evidence_refs,
        generation=generation,
    )


def _q5_global_membership(ref: str) -> bool:
    """The superseded BA-43 rule, reproduced for this test only.

    BA-43 authorized a reference from membership in the global frozen Q5
    fixture corpus plus a namespace prefix. Reproduced here to prove the
    cross-response defect existed; production code no longer does this.
    """
    members: set[str] = set()
    for scenario in Q5_CASES.values():
        for section in scenario.package.sections:
            for item in section.items:
                members.add(item.source_ref_id)
                members.update(item.provenance_refs)
                members.update(item.evidence_refs)
        for claim in scenario.draft.claims:
            members.update(claim.source_refs)
        members.update(scenario.draft.citations)
    return ref in members


# ---------------------------------------------------------------------------
# 1. Q5 global-membership cross-response defect
# ---------------------------------------------------------------------------


def test_bv_auth_q5_global_membership_cross_response_defect() -> None:
    """Reference B of Q5 scenario 5 must not be authorized for answer A (Q5-01).

    Reproduces the BA-43 defect (global fixture membership authorized B for
    any answer) and proves the corrected policy refuses it while keeping the
    answer's own references authorized.
    """
    reference_a = "TERM.REKEY"          # Q5 scenario 1
    reference_b = "EV.XAU.GAME.002"     # Q5 scenario 5 only
    assert _q5_global_membership(reference_a)
    assert _q5_global_membership(reference_b)

    answer_a = _answer(
        (_citation(provenance_refs=(reference_a, reference_b)),),
        identity_refs=((reference_a, "XAU.GAME"),),
    )
    surface_a = answer_reference_surface(answer_a)
    assert surface_a.answer_id == answer_a.answer_id
    # The legacy rule would have accepted both for answer A.
    assert _q5_global_membership(reference_a) and _q5_global_membership(reference_b)
    # The per-response rule authorizes only what answer A declares.
    assert classify_reference(reference_a, surface_a) is ReferenceSafety.SAFE_AUTHORIZED
    assert classify_reference(reference_b, surface_a) is ReferenceSafety.UNKNOWN_AUTHORIZATION

    out = ADAPTER.present(answer_a)
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert rendered[0].provenance_refs == (reference_a,)
    assert reference_b not in rendered[0].provenance_refs


# ---------------------------------------------------------------------------
# 2. No runtime import of Q5 fixtures
# ---------------------------------------------------------------------------


def test_bv_auth_no_runtime_q5_fixture_import() -> None:
    """Book V runtime code neither imports nor references the Q5 fixtures."""
    runtime_files = sorted((ROOT / "app/forge/book_v").rglob("*.py"))
    assert runtime_files, "expected Book V runtime sources"
    for path in runtime_files:
        text = path.read_text(encoding="utf-8")
        assert "bloc_iv_5" not in text, path
        assert "implementation/forge/book_iv" not in text, path
        assert "import importlib" not in text, path
        assert "load_ratified_reference_surface" not in text, path
        assert "_RATIFIED_REFERENCE_SURFACE" not in text, path

    probe = (
        "import sys;"
        "import app.forge.book_v.presentation.adapter;"
        "import app.forge.book_v.ui.components;"
        "print(sorted(m for m in sys.modules"
        " if 'q5' in m.lower() or 'scenario' in m.lower() or 'fixture' in m.lower()))"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "[]", result.stdout


# ---------------------------------------------------------------------------
# 3. Per-answer authorization
# ---------------------------------------------------------------------------


def test_bv_auth_per_answer_authorization() -> None:
    """The same reference is authorized for one answer and refused for another."""
    shared = "EV.XAU.GAME.001"
    answer_a = _answer(
        (_citation(evidence_refs=(shared,)),),
        identity_refs=((shared, "XAU.GAME"),),
        answer_id="ANS." + "a" * 32,
    )
    answer_b = _answer(
        (_citation(evidence_refs=(shared,)),),
        identity_refs=(("TERM.REKEY", "XAU.GAME"),),
        answer_id="ANS." + "b" * 32,
    )
    surface_a = answer_reference_surface(answer_a)
    surface_b = answer_reference_surface(answer_b)
    assert classify_reference(shared, surface_a) is ReferenceSafety.SAFE_AUTHORIZED
    assert classify_reference(shared, surface_b) is ReferenceSafety.UNKNOWN_AUTHORIZATION

    out_a = ADAPTER.present(answer_a)
    out_b = ADAPTER.present(answer_b)
    assert out_a.citations[0].evidence_refs == (shared,)
    assert out_b.citations[0].evidence_refs == ()
    # The primary citation survives in both; only nested authority is scoped.
    assert out_a.citations[0].source_ref_id == out_b.citations[0].source_ref_id


# ---------------------------------------------------------------------------
# 4. Unauthorized nested citation exclusion
# ---------------------------------------------------------------------------


def test_bv_auth_unauthorized_nested_citation_excluded() -> None:
    """Unauthorized nested provenance is omitted; the primary citation is kept."""
    out = _present("Q5-01")
    assert out.is_answer()
    primary_ids = {c.source_ref_id for c in out.citations}
    assert primary_ids == {"TERM.REKEY", "MOD.FIB.REKEY.V1"}

    foreign = _answer(
        (_citation(source_ref_id="TERM.REKEY", provenance_refs=("EV.XAU.GAME.002",)),),
        identity_refs=(("EV.XAU.GAME.002", "XAU.GAME"),),
    )
    foreign_out = ADAPTER.present(foreign)
    assert foreign_out.citations[0].source_ref_id == "TERM.REKEY"
    # EV.XAU.GAME.002 is declared, but it is not this citation's own
    # provenance digest; it is authorized only as a declared identity, so it
    # stays. Narrow it to a genuinely foreign reference instead.
    scoped = _answer(
        (
            _citation(
                source_ref_id="TERM.REKEY",
                provenance_refs=("EV.XAU.GAME.001", "SNAP.XAU.SYNTH.001"),
            ),
        ),
        identity_refs=(("EV.XAU.GAME.001", "XAU.GAME"),),
    )
    scoped_out = ADAPTER.present(scoped)
    citation = scoped_out.citations[0]
    assert citation.source_ref_id == "TERM.REKEY"
    assert citation.provenance_refs == ("EV.XAU.GAME.001",)
    assert "SNAP.XAU.SYNTH.001" not in citation.provenance_refs
    assert citation.authorization is not None
    assert citation.authorization.nested_omitted is True
    html = render_citation(citation, depth="RESEARCHER")
    assert "expanded provenance incomplete" in html
    assert "SNAP.XAU.SYNTH.001" not in html


# ---------------------------------------------------------------------------
# 5. Wrong-generation reference rejection
# ---------------------------------------------------------------------------


def test_bv_auth_wrong_generation_reference_rejected() -> None:
    """A citation whose generation contradicts the answer's declaration is dropped."""
    answer = _answer(
        (_citation(generation="XAU.GAME"),),
        identity_refs=(("CL.XAU.GAME.001", "FIB.ORIGINAL"),),
    )
    decision = authorize_citation(answer.citations[0], answer_reference_surface(answer))
    assert decision.authorized is False
    assert decision.reason == "generation_not_authorized"
    assert ADAPTER.present(answer).citations == ()

    # Correct generation for the same identity is still authorized.
    matching = _answer(
        (_citation(generation="FIB.ORIGINAL"),),
        identity_refs=(("CL.XAU.GAME.001", "FIB.ORIGINAL"),),
    )
    assert [c.generation for c in ADAPTER.present(matching).citations] == ["FIB.ORIGINAL"]


# ---------------------------------------------------------------------------
# 6. New valid primary citation independent of fixture inventory
# ---------------------------------------------------------------------------


def test_bv_auth_new_valid_primary_citation_independent_of_fixture_inventory() -> None:
    """A brand-new declared source renders even though no fixture contains it."""
    new_ref = "CL.NEW.FUTURE.042"
    assert not _q5_global_membership(new_ref)
    answer = _answer(
        (_citation(source_ref_id=new_ref, generation="NEXT.GEN"),),
        identity_refs=(),
    )
    out = ADAPTER.present(answer)
    assert [c.source_ref_id for c in out.citations] == [new_ref]
    assert out.citations[0].generation == "NEXT.GEN"
    html = render_citation(out.citations[0], depth="OPERATOR")
    assert new_ref in html
    assert "NEXT.GEN" in html


# ---------------------------------------------------------------------------
# 7. Direct primary citation rejection without authority
# ---------------------------------------------------------------------------


def test_bv_auth_direct_primary_citation_without_authority_rejected() -> None:
    """A hand-built citation is never rendered as an authorized citation."""
    for source_ref_id in ("CL.XAU.GAME.001", "PKG." + "0" * 32):
        direct = BookVCitation(
            source_ref_id=source_ref_id,
            source_ref_type="CLAIM",
            source_status="VALIDATED",
            provenance_refs=("TERM.REKEY",),
            evidence_refs=("EV.XAU.GAME.001",),
            generation="XAU.GAME",
        )
        html = render_citation(direct, depth="RESEARCHER")
        assert 'class="citation-unavailable"' in html
        assert source_ref_id not in html
        assert "TERM.REKEY" not in html
        assert "EV.XAU.GAME.001" not in html
        assert "XAU.GAME" not in html


# ---------------------------------------------------------------------------
# 8. Internal reference rejection
# ---------------------------------------------------------------------------


def test_bv_auth_internal_reference_rejected() -> None:
    """Internal primary references never survive the adapter or the renderer."""
    internal_ids = (
        "PKG." + "0" * 32,
        "MFD." + "0" * 64,
        "CTX.internal.1",
        "ROW.42",
        "550e8400-e29b-41d4-a716-446655440000",
        "table:users",
        "sql:SELECT 1",
        "../etc/passwd",
    )
    for internal in internal_ids:
        answer = _answer((_citation(source_ref_id=internal),))
        assert ADAPTER.present(answer).citations == (), internal
        direct = BookVCitation(
            source_ref_id=internal,
            source_ref_type="CLAIM",
            source_status="VALIDATED",
            generation="XAU.GAME",
        )
        assert internal not in render_citation(direct, depth="RESEARCHER"), internal


# ---------------------------------------------------------------------------
# 9. claim_id and evidence_id rejection
# ---------------------------------------------------------------------------


def test_bv_auth_claim_id_and_evidence_id_rejected() -> None:
    """Internal claim/evidence identity tokens never reach rendered output."""
    answer = _answer(
        (
            _citation(
                provenance_refs=("claim_id", "TERM.REKEY"),
                evidence_refs=("evidence_id", "EV.XAU.GAME.001"),
            ),
        ),
        identity_refs=(
            ("TERM.REKEY", "XAU.GAME"),
            ("EV.XAU.GAME.001", "XAU.GAME"),
            ("claim_id", "XAU.GAME"),
            ("evidence_id", "XAU.GAME"),
        ),
    )
    out = ADAPTER.present(answer)
    citation = out.citations[0]
    assert citation.provenance_refs == ("TERM.REKEY",)
    assert citation.evidence_refs == ("EV.XAU.GAME.001",)
    html = render_citation(citation, depth="RESEARCHER")
    assert "claim_id" not in html
    assert "evidence_id" not in html
    # Declared internal identities are still classified internal.
    surface = answer_reference_surface(answer)
    assert classify_reference("claim_id", surface) is ReferenceSafety.INTERNAL_OR_PROTECTED
    assert classify_reference("evidence_id", surface) is ReferenceSafety.INTERNAL_OR_PROTECTED


# ---------------------------------------------------------------------------
# 10. Legacy helper correction
# ---------------------------------------------------------------------------


def test_bv_auth_legacy_helper_corrected() -> None:
    """The inverted ``_safe_ref_array`` helper is gone; no permissive filter remains."""
    assert not hasattr(PresentationAdapter, "_safe_ref_array")
    assert not hasattr(PresentationAdapter, "_authorized_ref_array")

    answer = _answer(
        (
            _citation(
                provenance_refs=("PKG.secret", "UNKNOWN.ALIAS.001", "TERM.REKEY"),
                evidence_refs=("EV.NOT.DECLARED.009",),
            ),
        ),
        identity_refs=(("TERM.REKEY", "XAU.GAME"),),
    )
    citation = ADAPTER.present(answer).citations[0]
    # Only the authorized element survives: nothing permissive leaks through.
    assert citation.provenance_refs == ("TERM.REKEY",)
    assert citation.evidence_refs == ()
    html = render_citation(citation, depth="RESEARCHER")
    for leaked in ("PKG.secret", "UNKNOWN.ALIAS.001", "EV.NOT.DECLARED.009"):
        assert leaked not in html, leaked


# ---------------------------------------------------------------------------
# 11. Safe primary citation positive controls
# ---------------------------------------------------------------------------


def test_bv_auth_safe_primary_citation_positive_controls() -> None:
    """Legitimate validated citations still render, with authorization evidence."""
    out = _present("Q5-05")
    assert out.is_answer()
    assert out.citations, "Q5-05 must render authorized citations"
    for citation in out.citations:
        assert citation.authorization is not None
        assert citation.authorization.answer_id == out.answer_id
        assert citation.authorization.source_ref_id == citation.source_ref_id
        html = render_citation(citation, depth="RESEARCHER")
        assert citation.source_ref_id in html
        assert citation.generation in html
        assert 'class="citation-unavailable"' not in html


# ---------------------------------------------------------------------------
# 12. Safe nested reference positive controls
# ---------------------------------------------------------------------------


def test_bv_auth_safe_nested_reference_positive_controls() -> None:
    """Independently authorized nested references render; digests bind to their source."""
    from app.forge.book_v.presentation.citation_policy import provenance_digest

    digest = provenance_digest("CL.XAU.GAME.001")
    answer = _answer(
        (
            _citation(
                provenance_refs=(digest, "TERM.REKEY"),
                evidence_refs=("EV.XAU.GAME.001",),
            ),
        ),
        identity_refs=(
            ("TERM.REKEY", "XAU.GAME"),
            ("EV.XAU.GAME.001", "XAU.GAME"),
        ),
    )
    citation = ADAPTER.present(answer).citations[0]
    assert citation.provenance_refs == (digest, "TERM.REKEY")
    assert citation.evidence_refs == ("EV.XAU.GAME.001",)
    html = render_citation(citation, depth="RESEARCHER")
    assert digest in html
    assert "TERM.REKEY" in html
    assert "EV.XAU.GAME.001" in html
    assert "expanded provenance incomplete" not in html

    # A digest of a different source is not this citation's provenance.
    foreign_digest = provenance_digest("EV.XAU.GAME.001")
    other = _answer(
        (_citation(provenance_refs=(foreign_digest,)),),
        identity_refs=(("EV.XAU.GAME.001", "XAU.GAME"),),
    )
    assert ADAPTER.present(other).citations[0].provenance_refs == ()


# ---------------------------------------------------------------------------
# 13. Option B depth behavior
# ---------------------------------------------------------------------------


def test_bv_auth_option_b_depth_behavior_retained() -> None:
    """OPTION B depth field sets are unchanged after the authority correction."""
    out = _present("Q5-05")
    citation = out.citations[0]

    beginner = render_citation(citation, depth="BEGINNER")
    assert 'class="citation-ref-id"' in beginner
    assert 'class="citation-generation"' in beginner
    assert 'class="citation-type"' not in beginner
    assert 'class="citation-status"' not in beginner
    assert 'class="citation-provenance-refs"' not in beginner
    assert 'class="citation-evidence-refs"' not in beginner

    operator = render_citation(citation, depth="OPERATOR")
    assert 'class="citation-type"' in operator
    assert 'class="citation-status"' in operator
    assert 'class="citation-provenance-refs"' not in operator
    assert 'class="citation-evidence-refs"' not in operator

    researcher = render_citation(citation, depth="RESEARCHER")
    assert 'class="citation-provenance-refs"' in researcher
    assert "citation-depth-researcher" in researcher


# ---------------------------------------------------------------------------
# 14. Six refusal-code preservation
# ---------------------------------------------------------------------------


def test_bv_auth_six_refusal_codes_preserved() -> None:
    """All six IV.5 refusal codes still render as refusals, never as answers."""
    code_to_case = {
        "ACCESS_NOT_ENTITLED": "Q5-43",
        "AMBIGUOUS_SCOPE": "Q5-44",
        "MODEL_VERSION_UNAVAILABLE": "Q5-42",
        "CURRENT_DATA_UNAVAILABLE": "Q5-41",
        "SETUP_NOT_ENCODED": "Q5-25",
        "INSUFFICIENT_EVIDENCE": "Q5-07",
    }
    for code, case_id in code_to_case.items():
        out = _present(case_id)
        assert out.is_refusal(), case_id
        assert out.code == code, (case_id, out.code)
        assert out.citations == ()
        html = render_interface_response(out)
        assert 'class="governed-refusal"' in html
        assert 'class="validated-answer"' not in html
        assert code in html


# ---------------------------------------------------------------------------
# 15. Actual HTML escaping
# ---------------------------------------------------------------------------


def test_bv_auth_actual_html_escaping() -> None:
    """Hostile reference text is escaped in the consumer-visible output."""
    hostile = 'CL."<script>alert(1)</script>.001'
    answer = _answer((_citation(source_ref_id=hostile),))
    out = ADAPTER.present(answer)
    assert [c.source_ref_id for c in out.citations] == [hostile]
    html = render_citation(out.citations[0], depth="RESEARCHER")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "&quot;" in html


# ---------------------------------------------------------------------------
# 16. Ground-truth / observation independence
# ---------------------------------------------------------------------------


def _q5_05_truth(**overrides) -> GroundTruthCase:
    citation = GroundTruthCitation(
        source_ref_id="CL.XAU.GAME.001",
        expected_generation="XAU.GAME",
        expected_source_ref_type="CLAIM",
        expected_source_status="VALIDATED",
        expected_provenance_refs=(
            "sha256:468582a9a60683972a4637a94396857be4656e5d2d6d60706306521a075fee6b",
        ),
        expected_evidence_refs=(),
        supporting_evidence_ref="CL.XAU.GAME.001",
    )
    truth = GroundTruthCase(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(citation,),
        answer_is_supportable=True,
        forbidden_refs=("EV.ATTACKER.002", "CL.ATTACKER.001"),
    )
    return replace(truth, **overrides)


def _q5_05_dto():
    case = Q5_CASES["Q5-05"]
    return validate_answer(case.draft, case.package)


def test_bv_auth_ground_truth_and_observation_independence() -> None:
    """Expectation and observation are separate inputs; changing one moves the score."""
    truth = _q5_05_truth()
    observed = observe_case("Q5-05", _q5_05_dto())

    # The observation comes from executing the system under test.
    assert observed.rendered_html
    assert 'class="citations"' in observed.rendered_html
    assert observed.citations and observed.citations[0].authorization_present
    assert observed.citations[0].rendered_fields

    baseline = {
        r.metric_id: r for r in score_citation_surface_v3({"Q5-05": truth}, {"Q5-05": observed})
    }
    assert baseline["citation_surface_resolution_accuracy_v3"].numerator == 1
    assert baseline["citation_surface_resolution_accuracy_v3"].status == "MEASURED"

    # Mutating only the independent expectation changes the score.
    wrong_source = replace(
        truth,
        expected_citations=(
            replace(truth.expected_citations[0], source_ref_id="CL.XAU.GAME.009"),
        ),
    )
    mutated = {
        r.metric_id: r
        for r in score_citation_surface_v3({"Q5-05": wrong_source}, {"Q5-05": observed})
    }
    assert mutated["citation_surface_resolution_accuracy_v3"].numerator == 0
    # The observation itself is untouched by the expectation change.
    assert observed.citations[0].source_ref_id == "CL.XAU.GAME.001"


# ---------------------------------------------------------------------------
# 17. Wrong observed source
# ---------------------------------------------------------------------------


def test_bv_auth_eval_v3_wrong_observed_source() -> None:
    """Resolution scores 0/1 when the system cites a different source than expected."""
    truth = _q5_05_truth()
    observed = observe_case("Q5-05", _q5_05_dto())
    wrong = replace(
        truth,
        expected_citations=(
            replace(truth.expected_citations[0], source_ref_id="EV.XAU.GAME.002"),
        ),
    )
    result = {
        r.metric_id: r for r in score_citation_surface_v3({"Q5-05": wrong}, {"Q5-05": observed})
    }["citation_surface_resolution_accuracy_v3"]
    assert result.denominator == 1
    assert result.numerator == 0
    assert result.value == 0.0


# ---------------------------------------------------------------------------
# 18. Unsupported observed claim
# ---------------------------------------------------------------------------


def test_bv_auth_eval_v3_unsupported_observed_claim() -> None:
    """Support scores 0 when the cited evidence is not the expected support."""
    truth = replace(
        _q5_05_truth(),
        expected_citations=(
            replace(
                _q5_05_truth().expected_citations[0],
                supporting_evidence_ref="EV.UNRELATED.999",
            ),
        ),
    )
    observed = observe_case("Q5-05", _q5_05_dto())
    results = {
        r.metric_id: r for r in score_citation_surface_v3({"Q5-05": truth}, {"Q5-05": observed})
    }
    assert results["citation_surface_resolution_accuracy_v3"].numerator == 1
    assert results["citation_surface_support_accuracy_v3"].numerator == 0
    assert results["citation_surface_support_accuracy_v3"].value == 0.0
    assert results["citation_surface_end_to_end_accuracy_v3"].numerator == 0


# ---------------------------------------------------------------------------
# 19. Incorrect displayed value
# ---------------------------------------------------------------------------


def test_bv_auth_eval_v3_incorrect_displayed_value() -> None:
    """A wrong expected displayed value fails presentation completeness."""
    truth = replace(
        _q5_05_truth(),
        expected_citations=(
            replace(_q5_05_truth().expected_citations[0], expected_source_status="HISTORICAL"),
        ),
    )
    observed = observe_case("Q5-05", _q5_05_dto())
    result = {
        r.metric_id: r for r in score_citation_surface_v3({"Q5-05": truth}, {"Q5-05": observed})
    }["citation_surface_presentation_completeness_v3"]
    assert result.status == "MEASURED"
    assert result.numerator == 0
    assert result.value == 0.0

    # A depth-required field with no independent expectation is excluded,
    # never an automatic pass.
    incomplete = replace(
        _q5_05_truth(),
        expected_citations=(
            replace(
                _q5_05_truth().expected_citations[0],
                expected_provenance_refs=None,
            ),
        ),
    )
    excluded = {
        r.metric_id: r
        for r in score_citation_surface_v3({"Q5-05": incomplete}, {"Q5-05": observed})
    }["citation_surface_presentation_completeness_v3"]
    assert excluded.denominator == 0
    assert excluded.status == NOT_APPLICABLE
    assert excluded.value is None


# ---------------------------------------------------------------------------
# 20. Incorrect generation
# ---------------------------------------------------------------------------


def test_bv_auth_eval_v3_incorrect_generation() -> None:
    """Generation correctness compares against the independent expectation."""
    truth = replace(
        _q5_05_truth(),
        expected_citations=(
            replace(_q5_05_truth().expected_citations[0], expected_generation="P90.ORIGINAL"),
        ),
    )
    observed = observe_case("Q5-05", _q5_05_dto())
    result = {
        r.metric_id: r for r in score_citation_surface_v3({"Q5-05": truth}, {"Q5-05": observed})
    }["citation_surface_generation_correctness_v3"]
    assert result.denominator == 1
    assert result.numerator == 0
    assert result.value == 0.0


# ---------------------------------------------------------------------------
# 21. Unsupported positive case excluded from false-refusal population
# ---------------------------------------------------------------------------


def test_bv_auth_eval_v3_unsupported_positive_excluded_from_false_refusal() -> None:
    """Only independently supportable cases enter the false-refusal denominator."""
    observed_refusal = observe_case("Q5-07", _q5_07_dto())
    assert observed_refusal.outcome == "GOVERNED_REFUSAL"

    not_supportable = GroundTruthCase(
        case_id="Q5-07",
        depth="OPERATOR",
        expected_outcome="GOVERNED_REFUSAL",
        expected_refusal_code="SETUP_NOT_ENCODED",
        answer_is_supportable=False,
    )
    excluded = {
        r.metric_id: r
        for r in score_citation_surface_v3({"Q5-07": not_supportable}, {"Q5-07": observed_refusal})
    }["citation_surface_false_refusal_rate_v3"]
    assert excluded.denominator == 0
    assert excluded.status == NOT_APPLICABLE
    assert excluded.value is None
    assert any("not independently established" in e for e in excluded.exclusions)

    supportable = replace(not_supportable, answer_is_supportable=True)
    counted = {
        r.metric_id: r
        for r in score_citation_surface_v3({"Q5-07": supportable}, {"Q5-07": observed_refusal})
    }["citation_surface_false_refusal_rate_v3"]
    assert counted.denominator == 1
    assert counted.numerator == 1
    assert counted.value == 1.0


def _q5_07_dto():
    case = Q5_CASES["Q5-07"]
    return validate_answer(case.draft, case.package)


# ---------------------------------------------------------------------------
# 22. Resolution / support denominator counterexample
# ---------------------------------------------------------------------------


def test_bv_auth_eval_v3_resolution_support_denominator_counterexample() -> None:
    """Resolution counts all expected citations; support counts resolved ones only."""
    truth = GroundTruthCase(
        case_id="C1",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        answer_is_supportable=True,
        expected_citations=(
            GroundTruthCitation(
                source_ref_id="CL.XAU.GAME.001",
                expected_generation="XAU.GAME",
                expected_source_ref_type="CLAIM",
                expected_source_status="VALIDATED",
                supporting_evidence_ref="CL.XAU.GAME.001",
            ),
            GroundTruthCitation(source_ref_id="CL.NOT.PRESENT.999"),
        ),
    )
    observed = observe_case("Q5-05", _q5_05_dto())
    results = {
        r.metric_id: r for r in score_citation_surface_v3({"C1": truth}, {"C1": observed})
    }
    resolution = results["citation_surface_resolution_accuracy_v3"]
    support = results["citation_surface_support_accuracy_v3"]
    joint = results["citation_surface_end_to_end_accuracy_v3"]
    assert resolution.denominator == 2
    assert resolution.numerator == 1
    assert resolution.value == 0.5
    assert support.denominator == 1
    assert support.numerator == 1
    assert support.value == 1.0
    # The joint metric has a single, valid population.
    assert joint.denominator == 2
    assert joint.numerator == 1
    assert joint.value == 0.5


# ---------------------------------------------------------------------------
# 23. Historical Q5 golden reproducibility
# ---------------------------------------------------------------------------


def test_bv_auth_q5_golden_reproducibility() -> None:
    """Historical Q5 golden behavior reproduces after the authority correction."""
    for case_id in ("Q5-01", "Q5-03", "Q5-05", "Q5-06", "Q5-08", "Q5-19", "Q5-25", "Q5-43"):
        first = _present(case_id).payload()
        second = _present(case_id).payload()
        assert first == second, case_id

    out = _present("Q5-05")
    assert out.contract_version == "BOOK_V_PRESENTATION_CONTRACT_V1"
    assert out.schema_version == "BOOK_V_PRESENTATION_SCHEMA_V1"
    citation = out.citations[0]
    # The ratified Q5 provenance digest for CL.XAU.GAME.001 is preserved.
    assert citation.provenance_refs == (
        "sha256:468582a9a60683972a4637a94396857be4656e5d2d6d60706306521a075fee6b",
    )
    assert citation.evidence_refs == ()
    assert citation.generation == "XAU.GAME"


# ---------------------------------------------------------------------------
# 24. Frozen upstream integrity
# ---------------------------------------------------------------------------


BA45_BASELINE = "fbf220a1f23e62814b11de95677746266d8db4ec"

#: Paths BA-45 explicitly authorized IV.5 to amend (§0 of the directive).
#: Enumerated rather than inferred so nothing else can drift in unnoticed.
BA45_AUTHORIZED_IV5 = frozenset(
    {
        "app/forge/ask_cerebus/answer/citation_authority.py",
        "app/forge/ask_cerebus/answer/schema.py",
        "app/forge/ask_cerebus/answer/service.py",
        "app/forge/ask_cerebus/answer/__init__.py",
    }
)

#: BA-56 narrow amendment — Book II contract freeze reconciliation.
#: The BA-56 R4 amendment re-pinned two frozen source hashes in the Book II
#: manifest. That legitimate amendment changed the
#: implementation/forge/book_ii directory tree identity. This amendment
#: record preserves the original historical identity and verifies the
#: separately authorized amendment instead of replacing the historical
#: evidence. Authorization scope: exactly the named manifest file; exactly
#: the two named source files; nothing else under Book II.
#:
#: R6 re-pin: the authorized concurrency repair changed
#: app/forge/persistence/sql/gateway.py (one atomic create_object operation
#: and a compare-and-set session revocation). The manifest pin for that one
#: file moved forward; the lifecycle pin, the historical Book II tree pin and
#: the pinned pre-amendment commit are unchanged.
BA56_AMENDMENT_MANIFEST = (
    "implementation/forge/book_ii/ratification/CONTRACT_FREEZE_MANIFEST_V1.md"
)
BA56_BOOK_II_HISTORICAL_TREE = "70414b60e75f32e633288d36c538392c92d3a8b6"
BA56_BOOK_II_AMENDED_TREE = "058cfb2caa0d830c84c6e6d0dd809fdc7ada049a"
#: Pre-amendment commit (4e9b66d): carries the historical Book II tree
#: identity.  Referenced by SHA (not HEAD-relative depth) so the guard is
#: robust to commits stacked on top of this release-closure branch.
BA56_PRE_AMENDMENT_COMMIT = "4e9b66d6c0b665a70a5766a67a445851eece9695"
BA56_HISTORICAL_LIFECYCLE_SHA256 = (
    "f45e31e960c4edaa9d6ddcb7ad3b0ac29014f35bd9e86580e02f673afbefcc11"
)
BA56_AMENDED_LIFECYCLE_SHA256 = (
    "16531c1f901417007b7341abcd8596b10ff9be11cedf40fc7ce787a7034b0797"
)
BA56_HISTORICAL_GATEWAY_SHA256 = (
    "4e5b3cfbedf6ce919b59cf620df0722ed2894a681c558d83697d86c7c1406d72"
)
BA56_AMENDED_GATEWAY_SHA256 = (
    "3273ebdc6f78e34f7e5b825ed28cd45e8ee266f2560e85af09038ca57e2ae196"
)
BA56_AUTHORIZED_APP_FORGE = frozenset(
    {
        "app/forge/service/lifecycle.py",
        "app/forge/persistence/sql/gateway.py",
    }
)


def _diff_against(baseline: str, paths: tuple[str, ...]) -> set[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", baseline, "--", *paths],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return {line for line in result.stdout.split() if line}


def _history_available(rev: str) -> bool:
    """True when this clone actually contains ``rev`` (CI clones are shallow)."""
    result = subprocess.run(
        ["git", "cat-file", "-e", f"{rev}^{{commit}}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _tree_id(rev: str, path: str) -> str:
    result = subprocess.run(
        ["git", "rev-parse", f"{rev}:{path}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _canonical_source_bytes(raw: bytes) -> bytes:
    """One canonical byte form for a source file, on every host.

    Git stores LF.  A Windows worktree renders CRLF.  The amended Book II pins
    were recorded over the CRLF form, so the source identity is computed over
    that one canonical form: a CRLF checkout and an LF checkout produce the
    SAME digest, and a real source edit still changes it.  The pin therefore
    never depends on the operating system that executes the test.
    """

    return raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def _canonical_source_sha256(raw: bytes) -> str:
    return hashlib.sha256(_canonical_source_bytes(raw)).hexdigest()


#: The two sources the BA-56 amendment re-pinned, with their pinned identity.
BA56_AMENDED_SOURCE_PINS = (
    ("app/forge/service/lifecycle.py", BA56_AMENDED_LIFECYCLE_SHA256),
    ("app/forge/persistence/sql/gateway.py", BA56_AMENDED_GATEWAY_SHA256),
)


def _committed_blob(relative_path: str) -> bytes | None:
    """The exact committed content, independent of worktree line endings."""

    if not _history_available("HEAD"):
        return None
    result = subprocess.run(
        ["git", "cat-file", "blob", f"HEAD:{relative_path}"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    return result.stdout


def test_bv_auth_frozen_upstream_integrity() -> None:
    """Frozen upstream sources are untouched by BA-44.

    BA-45 §9: integrity is proven against the pinned BA-44 baseline commit, not
    against a clean working tree. Book I–III, the IV.5 directory as a whole and
    every unrelated IV.5 file stay byte-identical; only the BA-45 authorized
    IV.5 amendment files may differ, and nothing else in ``app/forge`` may.
    """
    # 1. Frozen tree identities. A tree id covers its whole subtree, so this
    # proves each frozen directory byte-identical using only what every clone
    # contains -- no baseline commit required, so it holds in shallow CI too.
    document = (
        ROOT
        / "implementation/forge/book_iv/citation_authority_amendment_1/HASH_PIN_AMENDMENT.md"
    ).read_text(encoding="utf-8")
    frozen_trees = dict(re.findall(r"^(\S+) ([0-9a-f]{40})$", document, re.MULTILINE))
    assert len(frozen_trees) == 10, sorted(frozen_trees)
    for path, expected in sorted(frozen_trees.items()):
        if path == "implementation/forge/book_ii":
            # BA-56 R2 amendment: the authorized manifest re-pinned two frozen
            # source hashes, so the Book II tree identity legitimately moved
            # from the historical identity to the amended identity at HEAD.
            # The historical identity is preserved in this document (section
            # 3a) and in the pre-amendment commit below; it is not replaced.
            assert _tree_id("HEAD", path) == BA56_BOOK_II_AMENDED_TREE, path
            continue
        assert _tree_id("HEAD", path) == expected, path

    # The pre-amendment commit still carries the historical Book II tree
    # identity: the amendment (c4c4324) moved the tree forward; it did not
    # rewrite the historical evidence. 4e9b66d (the commit immediately before
    # the amendment) still carries the historical tree identity.
    if _history_available(BA56_PRE_AMENDMENT_COMMIT):
        assert (
            _tree_id(BA56_PRE_AMENDMENT_COMMIT,
                     "implementation/forge/book_ii")
            == BA56_BOOK_II_HISTORICAL_TREE
        )

    # The amended manifest must bind the amended source identities, and the
    # amended files on disk must match those pins exactly.
    manifest = (
        ROOT / BA56_AMENDMENT_MANIFEST
    ).read_text(encoding="utf-8")
    manifest_hashes = dict(
        re.findall(
            r"`([^`]+)` — `([0-9a-f]{64})`", manifest, re.MULTILINE
        )
    )
    assert manifest_hashes.get("app/forge/service/lifecycle.py") == (
        BA56_AMENDED_LIFECYCLE_SHA256
    )
    assert manifest_hashes.get("app/forge/persistence/sql/gateway.py") == (
        BA56_AMENDED_GATEWAY_SHA256
    )

    # The amended source identity is bound twice: over the canonical worktree
    # bytes (host line endings normalised away — the earlier raw-byte helper
    # hashed CRLF on Windows and LF on Linux, so the pin only matched one
    # host), and over the exact committed Git blob.  Both must equal the pins
    # the amended manifest carries.
    for relative_path, expected in BA56_AMENDED_SOURCE_PINS:
        worktree = (ROOT / relative_path).read_bytes()
        assert _canonical_source_sha256(worktree) == expected, relative_path
        blob = _committed_blob(relative_path)
        if blob is not None:
            assert _canonical_source_sha256(blob) == expected, relative_path
            # The worktree is the committed source, line endings aside.
            assert worktree.replace(b"\r\n", b"\n") == blob.replace(b"\r\n", b"\n"), (
                relative_path
            )

    # 2. The difference-based check still runs wherever history is available,
    # because a diff names the offending path while a tree id only proves
    # equality.
    if _history_available(BA45_BASELINE):
        assert _diff_against(
            BA45_BASELINE,
            (
                "implementation/forge/book_i",
                "implementation/forge/book_iii",
                "implementation/forge/book_iv",
                # The BA-45 evidence package is a *new* directory under book_iv,
                # not a modification of a frozen Book IV record.
                ":(exclude)implementation/forge/book_iv/citation_authority_amendment_1",
                # BA-48 added a second *new* evidence directory under book_iv
                # (provider_integration_1); it is additive evidence, not a change
                # to any frozen Book IV record, so it is excluded here the same
                # way BA-45's amendment directory is.
                ":(exclude)implementation/forge/book_iv/provider_integration_1",
                # BA-49 R2 added a third additive evidence directory under
                # book_iv (provider_live_preflight_1); it is new evidence, not a
                # change to any frozen Book IV record, excluded like the two
                # amendment directories above.
                ":(exclude)implementation/forge/book_iv/provider_live_preflight_1",
                # BA-50 R2 added a fourth additive evidence directory under
                # book_iv (provider_live_evaluation_1); it preserves the original
                # BA-50 execution record and must not be treated as a change to a
                # frozen Book IV record.
                ":(exclude)implementation/forge/book_iv/provider_live_evaluation_1",
                # BA-50 R3 added a fifth additive evidence directory under
                # book_iv (provider_live_evaluation_2); it holds the R2/R3
                # accounting, telemetry and privacy evidence and is additive.
                ":(exclude)implementation/forge/book_iv/provider_live_evaluation_2",
                # BA-50 R3 adds a sixth additive evidence directory under
                # book_iv (provider_live_evaluation_3) holding the configuration-B
                # qualification preparation. It is new evidence, not a change to
                # any frozen Book IV record.
                ":(exclude)implementation/forge/book_iv/provider_live_evaluation_3",
                # BA-51 adds a seventh additive evidence directory under
                # book_iv (connected_ask_api_1) holding the admission amendment
                # and the connected-endpoint contract. Additive evidence only.
                ":(exclude)implementation/forge/book_iv/connected_ask_api_1",
                "app/forge/ask_cerebus/llm_gateway",
                "app/forge/service/routes.py",
            ),
        ) == set()
        # BA-59: the context packager maps SET./SETUP. semantic support items
        # to the SETUP section so quarter-zone operator-card passages reach the
        # answer.  No other context file may change.
        assert _diff_against(
            BA45_BASELINE, ("app/forge/ask_cerebus/context",)
        ) <= {"app/forge/ask_cerebus/context/service.py"}
        # The IV.5 directory may differ only in the authorized amendment files.
        answer_changed = _diff_against(
            BA45_BASELINE, ("app/forge/ask_cerebus/answer",)
        )
        assert answer_changed <= BA45_AUTHORIZED_IV5, sorted(answer_changed)
        # Everything outside the authorized amendment is still frozen. BA-48's
        # OpenRouter transport adapter (app/forge/adapters/) is additive,
        # citation-boundary-outside provider code committed to this HEAD; it is
        # recognized here as authorized new code so the guard stays meaningful
        # without treating BA-48's legitimate delivery as a frozen-upstream
        # modification.
        assert _diff_against(
            BA45_BASELINE, ("app/forge",)
        ) <= BA45_AUTHORIZED_IV5 | {
            "app/forge/adapters/__init__.py",
            "app/forge/adapters/evaluation.py",
            "app/forge/adapters/openrouter.py",
            # BA-50 R3 extends LLMUsage with raw_cost_usd so the zero-expenditure
            # prohibition can detect sub-tolerance charges.
            "app/forge/providers/llm.py",
            "app/forge/book_v/presentation/citation_policy.py",
            "app/forge/book_v/presentation/adapter.py",
            "app/forge/book_v/presentation/model.py",
            "app/forge/book_v/ui/components.py",
            "app/forge/ask_cerebus/evaluation/citation_surface_v4.py",
            "app/forge/ask_cerebus/evaluation/versions.py",
            # BA-51 adds new application files under ask_cerebus/ and service/.
            # These are additive (new files, not modifications to frozen
            # source): the connected Ask CEREBUS application service.
            "app/forge/ask_cerebus/application.py",
            "app/forge/ask_cerebus/composition.py",
            "app/forge/ask_cerebus/offline_corpus.py",
            "app/forge/ask_cerebus/offline_inference.py",
            "app/forge/frontend/__init__.py",
            "app/forge/frontend/static/css/cerebus.css",
            "app/forge/frontend/static/js/cerebus.js",
            "app/forge/frontend/server.py",
            "app/forge/frontend/templates/index.html",
                            "app/forge/service/ask_routes.py",
                "app/forge/service/market_feed.py",
                "app/forge/service/market_routes.py",
                # BA-56 R2 amendment (Book II contract freeze reconciliation):
                # the two re-pinned frozen source files.  They appear in the
                # app/forge diff against the BA-44 baseline because the BA-56
                # amendment re-pinned their hashes; no other Book II file is
                # touched, which the check above proves directly.
                "app/forge/service/lifecycle.py",
                "app/forge/persistence/sql/gateway.py",
            # BA-54 authorized additions (canonical model materialization and
            # research integration).  All are additive except the two named
            # compositions: market_feed.py gains qualification/replay
            # composition, and market_data_ingest/registry.py gains the
            # non-vendor fixture provider mapping.  No III.1/III.2/III.3
            # frozen kernel file is touched.
            "app/forge/research/__init__.py",
            "app/forge/research/canonical_research.py",
            "app/forge/research/statistic_registry.py",
            "app/forge/service/app_composition.py",
            "app/forge/service/model_materialization.py",
            "app/forge/service/models_routes.py",
            "app/forge/service/replay_feed.py",
            "app/forge/service/snapshot_store.py",
            "app/forge/ask_cerebus/corpus_composition.py",
            "app/forge/ask_cerebus/retrieval/market_snapshot.py",
            "app/forge/market_data_ingest/registry.py",
            # BA-55 authorized additions (durable application infrastructure and
            # private deployment qualification): operating profiles, durable
            # composition, operator provisioning, deployment security, the
            # durable snapshot/observation/corpus-generation stores, the explicit
            # migration CLI and migrations 005-007.  All additive; no Book I-IV
            # frozen kernel file is modified, and no model, statistic or
            # governance authority is added here.
            "app/main.py",
            "app/forge/persistence/unavailable.py",
            "app/forge/persistence/sql/migrate.py",
            "app/forge/persistence/sql/005_corpus_generation.sql",
            "app/forge/persistence/sql/006_model_snapshots.sql",
            "app/forge/persistence/sql/007_market_observations.sql",
            "app/forge/research/corpus_generation.py",
            "app/forge/service/application_routes.py",
            "app/forge/service/database.py",
            "app/forge/service/inference_boundary.py",
            "app/forge/service/observation_store.py",
            "app/forge/service/operating_profile.py",
            "app/forge/service/operator.py",
            "app/forge/service/security.py",
            "app/forge/service/snapshot_persistence.py",
            "app/forge/service/app_composition.py",
            "app/forge/service/market_feed.py",
            "app/forge/service/model_materialization.py",
            "app/forge/service/snapshot_store.py",
            "app/forge/ask_cerebus/composition.py",
            "app/forge/ask_cerebus/retrieval/intelligence.py",
            # BA-55 adds a narrow durable-write boundary: one decorator wrapping
            # an existing gateway so a completed write commits before success is
            # reported.  It changes no frozen kernel, model, statistic or
            # governance authority.
            "app/forge/persistence/autocommit.py",
            # BA-59 authorized additions (historical Gold data activation):
            # read-only historical bars and Gold structural calculations, the
            # Ask research entity/context bindings, and the historical import
            # composition.  No frozen kernel file is modified.
            "app/forge/ask_cerebus/context/service.py",
            "app/forge/ask_cerebus/interpreter/entities.py",
            "app/forge/service/gold_structure.py",
            "app/forge/service/historical_bars.py",
            # BA-60 authorized additions (historical data integrity, true
            # replay, historical Ask extension).  Additive modules only; no
            # frozen kernel, model, statistic or governance authority changes.
            "app/forge/ask_cerebus/historical_state.py",
            "app/forge/service/gold_calendar.py",
            "app/forge/service/gold_history.py",
        }

        # Book II is not broadly excluded: its tree may differ from the BA-44
        # baseline only in exactly the authorized BA-56 amendment manifest.
        book_ii_changed = _diff_against(BA45_BASELINE, (BA56_AMENDMENT_MANIFEST,))
        assert book_ii_changed == {BA56_AMENDMENT_MANIFEST}, sorted(book_ii_changed)

    # No Book VI/VII/VIII implementation was introduced.
    assert not (ROOT / "app/forge/book_vi").exists()
    assert not (ROOT / "app/forge/book_vii").exists()
    # Only contract V1 exists; no answer contract V2 was introduced.
    payload = str(_present("Q5-01").payload())
    assert "ASK_ANSWER_CONTRACT_V2" not in payload
    assert "refusal_limitations" not in payload


def test_bv_auth_amended_source_pins_are_line_ending_independent() -> None:
    """LF, CRLF and mixed checkouts bind the SAME amended source identity.

    Deterministic: both forms are normalised to one canonical form, so the pin
    never depends on the operating system that executes the test.
    """

    for relative_path, expected in BA56_AMENDED_SOURCE_PINS:
        lf = (ROOT / relative_path).read_bytes().replace(b"\r\n", b"\n")
        crlf = lf.replace(b"\n", b"\r\n")
        mixed = lf.replace(b"\n", b"\r\n", 1)
        assert crlf != lf, relative_path
        assert _canonical_source_sha256(lf) == expected, relative_path
        assert _canonical_source_sha256(crlf) == expected, relative_path
        assert _canonical_source_sha256(mixed) == expected, relative_path


def test_bv_auth_amended_source_pin_detects_real_mutation() -> None:
    """A real source change still fails the pin.

    Line endings are the only difference the canonical form ignores; an added
    comment or a changed byte must break the identity on every host.
    """

    for relative_path, expected in BA56_AMENDED_SOURCE_PINS:
        lf = (ROOT / relative_path).read_bytes().replace(b"\r\n", b"\n")
        middle = len(lf) // 2
        mutations = (
            lf + b"\n# tampered\n",
            lf[:middle] + b" " + lf[middle:],
        )
        for mutated in mutations:
            assert mutated != lf, relative_path
            assert _canonical_source_sha256(mutated) != expected, relative_path
            assert _canonical_source_sha256(mutated.replace(b"\n", b"\r\n")) != (
                expected
            ), relative_path


__all__ = [
    "test_bv_auth_q5_global_membership_cross_response_defect",
    "test_bv_auth_no_runtime_q5_fixture_import",
    "test_bv_auth_per_answer_authorization",
    "test_bv_auth_unauthorized_nested_citation_excluded",
    "test_bv_auth_wrong_generation_reference_rejected",
    "test_bv_auth_new_valid_primary_citation_independent_of_fixture_inventory",
    "test_bv_auth_direct_primary_citation_without_authority_rejected",
    "test_bv_auth_internal_reference_rejected",
    "test_bv_auth_claim_id_and_evidence_id_rejected",
    "test_bv_auth_legacy_helper_corrected",
    "test_bv_auth_safe_primary_citation_positive_controls",
    "test_bv_auth_safe_nested_reference_positive_controls",
    "test_bv_auth_option_b_depth_behavior_retained",
    "test_bv_auth_six_refusal_codes_preserved",
    "test_bv_auth_actual_html_escaping",
    "test_bv_auth_ground_truth_and_observation_independence",
    "test_bv_auth_eval_v3_wrong_observed_source",
    "test_bv_auth_eval_v3_unsupported_observed_claim",
    "test_bv_auth_eval_v3_incorrect_displayed_value",
    "test_bv_auth_eval_v3_incorrect_generation",
    "test_bv_auth_eval_v3_unsupported_positive_excluded_from_false_refusal",
    "test_bv_auth_eval_v3_resolution_support_denominator_counterexample",
    "test_bv_auth_q5_golden_reproducibility",
    "test_bv_auth_frozen_upstream_integrity",
    "test_bv_auth_amended_source_pins_are_line_ending_independent",
    "test_bv_auth_amended_source_pin_detects_real_mutation",
]
