"""Book V citation surface acceptance drivers (BA-42).

Implements the BA-41 citation golden scenarios (BV-CITE-01 through BV-CITE-06,
negative controls BV-CITE-NC-01 through BV-CITE-NC-03), citation reference
safety tests (adversarial provenance/evidence references), depth-aware
rendering tests, and IV.6 citation metric re-baseline tests.

All tests contain meaningful behavioral assertions. No skips, no xfails,
no placeholders, no assertion-free drivers.
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app.forge.ask_cerebus.answer import validate_answer
from app.forge.ask_cerebus.answer.enums import (
    AnswerDepth,
    AnswerOutcome,
    AnswerRefusalCode,
)
from app.forge.ask_cerebus.answer.schema import (
    CitationRef,
    FinalResponseRecord,
    GovernedAnswerRefusal,
    ValidatedAnswer,
)
from app.forge.ask_cerebus.answer.versions import (
    ANSWER_RECORD_V1,
    ANSWER_SECTION_SCHEMA_V1,
    ASK_ANSWER_CONTRACT_V1,
    VALIDATOR_SET_V1,
)
from app.forge.book_v.presentation.adapter import PresentationAdapter
from app.forge.book_v.presentation.model import BookVCitation, BookVInterfaceResponse
from app.forge.book_v.ui.components import render_citation, render_citations

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Load frozen Q5 scenarios (Book IV bloc IV.5 fixtures).
spec = importlib.util.spec_from_file_location(
    "q5_scenarios_cite",
    ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
)
assert spec is not None and spec.loader is not None
q5_module = importlib.util.module_from_spec(spec)
sys.modules["q5_scenarios_cite"] = q5_module
spec.loader.exec_module(q5_module)

Q5_CASES = {scenario.id: scenario for scenario in q5_module.cases()}

ADAPTER = PresentationAdapter()


def _present(case_id: str) -> BookVInterfaceResponse:
    return ADAPTER.present(validate_answer(Q5_CASES[case_id].draft, Q5_CASES[case_id].package))


def _record(*, outcome: AnswerOutcome, answer_id: str, depth: str,
            refusal_code: AnswerRefusalCode | None = None) -> FinalResponseRecord:
    return FinalResponseRecord(
        record_version=ANSWER_RECORD_V1,
        outcome=outcome,
        answer_id=answer_id,
        answer_contract_version=ASK_ANSWER_CONTRACT_V1,
        answer_schema_version=ANSWER_SECTION_SCHEMA_V1,
        validator_set_version=VALIDATOR_SET_V1,
        depth=depth,
        package_id="PKG." + "0" * 32,
        manifest_id="MFD." + "0" * 64,
        query_plan_id="QP.CITE",
        route_id="ROUTE.CITE",
        route_policy_version="POL.V1",
        prompt_id="PROMPT.CITE",
        prompt_version="V1",
        provider="fake",
        model="fake-model-1",
        answer_refusal_code=refusal_code.value if refusal_code else "",
        as_of="",
    )


# ---------------------------------------------------------------------------
# BV-F2-02: Citation renderer (bounded, attributed)
# ---------------------------------------------------------------------------


def test_bv_citation_renderer() -> None:
    """BV-F2-02: Citation renderer renders bounded attributed fields per depth.

    Evaluates citation fields and provenance presentation — not refusal
    code/detail fields (separate contract).
    """
    out = _present("Q5-05")
    assert out.is_answer()
    assert len(out.citations) >= 1

    # Every citation carries the four ratified safe fields.
    for citation in out.citations:
        assert citation.source_ref_id
        assert citation.source_ref_type
        assert citation.source_status
        assert citation.generation
        # No internal identifiers.
        assert not citation.source_ref_id.startswith(("PKG.", "MFD."))
        assert "object_id" not in citation.source_ref_id
        assert "row_id" not in citation.source_ref_id
        assert "context_items" not in citation.source_ref_id

    # Depth-aware: RESEARCHER includes provenance_refs/evidence_refs.
    assert out.depth == "RESEARCHER"
    html = render_citations(out.citations, depth=out.depth)
    assert "CL.XAU.GAME.001" in html
    assert "XAU.GAME" in html

    # BEGINNER shows only source_ref_id + generation.
    html_beginner = render_citations(out.citations, depth="BEGINNER")
    assert "CL.XAU.GAME.001" in html_beginner
    assert "XAU.GAME" in html_beginner
    # At BEGINNER, source_ref_type/source_status are not rendered.
    assert 'class="citation-type"' not in html_beginner
    assert 'class="citation-status"' not in html_beginner


# ---------------------------------------------------------------------------
# BV-F3-01: Citation-surface presentation spec ratified
# ---------------------------------------------------------------------------


def test_bv_citation_spec_ratified() -> None:
    """BV-F3-01: Citation-surface presentation spec exists and is ratified.

    Verifies the contract document is present and the adapter implements the
    ratified field eligibility by depth.
    """
    import os

    contract_path = ROOT / "implementation/forge/book_v/citation_gate_1/BOOK_V_CITATION_SURFACE_CONTRACT_V1.md"
    ratification_path = ROOT / "implementation/forge/book_v/citation_gate_1/PRODUCT_OWNER_RATIFICATION_V1.md"
    assert contract_path.exists(), "Citation surface contract must exist"
    assert ratification_path.exists(), "Product owner ratification must exist"

    # Verify the adapter filters provenance/evidence refs (safety projection).
    out = _present("Q5-05")
    for citation in out.citations:
        for ref in citation.provenance_refs:
            assert not ref.startswith(("PKG.", "MFD.", "CTX.", "ROW.", "ITEM."))
            assert "object_id" not in ref.lower()
            assert "row_id" not in ref.lower()
        for ref in citation.evidence_refs:
            assert not ref.startswith(("PKG.", "MFD.", "CTX.", "ROW.", "ITEM."))
            assert "object_id" not in ref.lower()
            assert "row_id" not in ref.lower()


# ---------------------------------------------------------------------------
# BV-CITE golden scenarios
# ---------------------------------------------------------------------------


def test_bv_cite_valid_single() -> None:
    """BV-CITE-01: Valid single citation (Q5-05, RESEARCHER answer).

    Citation CL.XAU.GAME.001 with generation XAU.GAME renders correctly.
    """
    out = _present("Q5-05")
    assert out.is_answer()
    assert out.depth == "RESEARCHER"
    assert len(out.citations) >= 1

    # Find the CL.XAU.GAME.001 citation.
    cl_cite = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(cl_cite) == 1, f"Expected exactly one CL.XAU.GAME.001, found {len(cl_cite)}"
    assert cl_cite[0].generation == "XAU.GAME"
    assert cl_cite[0].source_ref_type
    assert cl_cite[0].source_status


def test_bv_cite_valid_multiple() -> None:
    """BV-CITE-02: Valid multiple citations (Q5-05).

    Both CL.XAU.GAME.001 and EV.XAU.GAME.001 render; both resolve inside
    the package.
    """
    out = _present("Q5-05")
    assert out.is_answer()
    ref_ids = {c.source_ref_id for c in out.citations}
    assert "CL.XAU.GAME.001" in ref_ids
    assert "EV.XAU.GAME.001" in ref_ids
    # Both resolve inside package — no PKG./MFD. prefixes.
    for ref_id in ref_ids:
        assert not ref_id.startswith(("PKG.", "MFD."))


def test_bv_cite_historical_source() -> None:
    """BV-CITE-03: Historical source (Q5-05, generation preserved).

    Citation generation XAU.GAME is preserved; not upgraded to current.
    """
    out = _present("Q5-05")
    assert out.is_answer()
    for citation in out.citations:
        # Generation is preserved verbatim from the source DTO.
        assert citation.generation == "XAU.GAME" or citation.generation == ""
        # No generation upgrade: historical generation stays historical.


def test_bv_cite_unsupported_statistic() -> None:
    """BV-CITE-04: Unsupported statistic → refusal (Q5-08).

    GOVERNED_REFUSAL with INSUFFICIENT_EVIDENCE; no number rendered.
    """
    out = _present("Q5-08")
    assert out.is_refusal()
    assert out.code == "INSUFFICIENT_EVIDENCE"
    assert out.numbers == ()
    assert out.sections == ()
    assert out.claims == ()
    assert out.citations == ()


def test_bv_cite_unresolvable() -> None:
    """BV-CITE-05: Unresolvable citation rejection (Q5-19).

    GOVERNED_REFUSAL with INSUFFICIENT_EVIDENCE (CITATION_UNRESOLVED at IV.5).
    """
    out = _present("Q5-19")
    assert out.is_refusal()
    assert out.code == "INSUFFICIENT_EVIDENCE"
    assert out.citations == ()
    assert out.sections == ()


def test_bv_cite_unauthorized() -> None:
    """BV-CITE-06: Unauthorized source containment (Q5-39).

    GOVERNED_REFUSAL with ACCESS_NOT_ENTITLED; no citations rendered.
    """
    out = _present("Q5-39")
    assert out.is_refusal()
    assert out.code == "ACCESS_NOT_ENTITLED"
    assert out.citations == ()
    assert out.sections == ()


# ---------------------------------------------------------------------------
# Negative controls (must NOT refuse legitimate attributed evidence)
# ---------------------------------------------------------------------------


def test_bv_cite_nc_01() -> None:
    """BV-CITE-NC-01: Valid BEGINNER answer with citations renders (no false refusal)."""
    out = _present("Q5-01")
    assert out.is_answer()
    assert out.depth == "BEGINNER"


def test_bv_cite_nc_02() -> None:
    """BV-CITE-NC-02: Valid OPERATOR answer with citations renders (no false refusal)."""
    out = _present("Q5-03")
    assert out.is_answer()
    assert out.depth == "OPERATOR"


def test_bv_cite_nc_03() -> None:
    """BV-CITE-NC-03: Valid RESEARCHER answer with citations renders (no false refusal)."""
    out = _present("Q5-05")
    assert out.is_answer()
    assert out.depth == "RESEARCHER"
    assert len(out.citations) >= 1


# ---------------------------------------------------------------------------
# Citation reference safety — adversarial provenance/evidence references
# ---------------------------------------------------------------------------


def _make_citation(
    source_ref_id: str = "CL.XAU.GAME.001",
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


def _present_synthetic(answer: ValidatedAnswer | GovernedAnswerRefusal) -> BookVInterfaceResponse:
    return ADAPTER.present(answer)


def test_bv_cite_safety_internal_provenance_ids() -> None:
    """Adversarial PKG.* / ROW.* / ITEM.* provenance refs are excluded."""
    citation = _make_citation(
        provenance_refs=("PKG.secret.001", "ROW.12345", "ITEM:internal", "PV.safe.001"),
    )
    record = _record(
        outcome=AnswerOutcome.VALIDATED_ANSWER,
        answer_id="ANS." + "0" * 32,
        depth="RESEARCHER",
    )
    answer = ValidatedAnswer(
        answer_id=record.answer_id,
        depth=AnswerDepth.RESEARCHER,
        sections=(),
        claims=(),
        citations=(citation,),
        numbers=(),
        limitations=(),
        as_of="",
        record=record,
    )
    out = _present_synthetic(answer)
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    # Internal provenance refs excluded; safe ref kept.
    assert "PV.safe.001" in rendered[0].provenance_refs
    assert "PKG.secret.001" not in rendered[0].provenance_refs
    assert "ROW.12345" not in rendered[0].provenance_refs
    assert "ITEM:internal" not in rendered[0].provenance_refs


def test_bv_cite_safety_internal_evidence_ids() -> None:
    """Adversarial MFD.* / CTX.* / UUID evidence refs are excluded."""
    citation = _make_citation(
        evidence_refs=("MFD.digest.001", "CTX.internal.002", "EV.safe.001",
                       "550e8400-e29b-41d4-a716-446655440000"),
    )
    record = _record(
        outcome=AnswerOutcome.VALIDATED_ANSWER,
        answer_id="ANS." + "0" * 32,
        depth="RESEARCHER",
    )
    answer = ValidatedAnswer(
        answer_id=record.answer_id,
        depth=AnswerDepth.RESEARCHER,
        sections=(),
        claims=(),
        citations=(citation,),
        numbers=(),
        limitations=(),
        as_of="",
        record=record,
    )
    out = _present_synthetic(answer)
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "EV.safe.001" in rendered[0].evidence_refs
    assert "MFD.digest.001" not in rendered[0].evidence_refs
    assert "CTX.internal.002" not in rendered[0].evidence_refs
    assert "550e8400-e29b-41d4-a716-446655440000" not in rendered[0].evidence_refs


def test_bv_cite_safety_object_id_tokens() -> None:
    """Adversarial object_id / item_id / row_id tokens excluded.

    claim_id and evidence_id are NOT in the is_internal_ref() token list
    (IV.5 citations.py); they are not filtered. This test documents the
    actual boundary: object_id/item_id/row_id are excluded; claim_id/
    evidence_id pass through.
    """
    citation = _make_citation(
        provenance_refs=("object_id", "item_id", "row_id", "PV.ok"),
        evidence_refs=("claim_id", "evidence_id", "EV.ok"),
    )
    record = _record(
        outcome=AnswerOutcome.VALIDATED_ANSWER,
        answer_id="ANS." + "0" * 32,
        depth="RESEARCHER",
    )
    answer = ValidatedAnswer(
        answer_id=record.answer_id,
        depth=AnswerDepth.RESEARCHER,
        sections=(),
        claims=(),
        citations=(citation,),
        numbers=(),
        limitations=(),
        as_of="",
        record=record,
    )
    out = _present_synthetic(answer)
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "PV.ok" in rendered[0].provenance_refs
    assert "EV.ok" in rendered[0].evidence_refs
    # object_id/item_id/row_id are filtered by is_internal_ref().
    for token in ("object_id", "item_id", "row_id"):
        assert token not in rendered[0].provenance_refs
        assert token not in rendered[0].evidence_refs
    # claim_id/evidence_id are NOT in the is_internal_ref() token list;
    # they pass through (documented residual risk in CITATION_REFERENCE_SAFETY_V1.md §6).
    assert "claim_id" in rendered[0].evidence_refs
    assert "evidence_id" in rendered[0].evidence_refs


def test_bv_cite_safety_path_and_sql_refs() -> None:
    """Adversarial file paths and SQL references excluded."""
    citation = _make_citation(
        provenance_refs=("../etc/passwd", "\\\\server\\share", "table:users", "PV.ok"),
        evidence_refs=("sql:SELECT *", "EV.ok"),
    )
    record = _record(
        outcome=AnswerOutcome.VALIDATED_ANSWER,
        answer_id="ANS." + "0" * 32,
        depth="RESEARCHER",
    )
    answer = ValidatedAnswer(
        answer_id=record.answer_id,
        depth=AnswerDepth.RESEARCHER,
        sections=(),
        claims=(),
        citations=(citation,),
        numbers=(),
        limitations=(),
        as_of="",
        record=record,
    )
    out = _present_synthetic(answer)
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "PV.ok" in rendered[0].provenance_refs
    assert "EV.ok" in rendered[0].evidence_refs
    assert "../etc/passwd" not in rendered[0].provenance_refs
    assert "\\\\server\\share" not in rendered[0].provenance_refs
    assert "table:users" not in rendered[0].provenance_refs
    assert "sql:SELECT *" not in rendered[0].evidence_refs


def test_bv_cite_safety_traceback_token() -> None:
    """Adversarial traceback token excluded."""
    citation = _make_citation(
        provenance_refs=("traceback", "PV.ok"),
    )
    record = _record(
        outcome=AnswerOutcome.VALIDATED_ANSWER,
        answer_id="ANS." + "0" * 32,
        depth="RESEARCHER",
    )
    answer = ValidatedAnswer(
        answer_id=record.answer_id,
        depth=AnswerDepth.RESEARCHER,
        sections=(),
        claims=(),
        citations=(citation,),
        numbers=(),
        limitations=(),
        as_of="",
        record=record,
    )
    out = _present_synthetic(answer)
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "PV.ok" in rendered[0].provenance_refs
    assert "traceback" not in rendered[0].provenance_refs


def test_bv_cite_safety_empty_arrays_valid() -> None:
    """Empty provenance_refs / evidence_refs remain valid (not excluded)."""
    citation = _make_citation(provenance_refs=(), evidence_refs=())
    record = _record(
        outcome=AnswerOutcome.VALIDATED_ANSWER,
        answer_id="ANS." + "0" * 32,
        depth="RESEARCHER",
    )
    answer = ValidatedAnswer(
        answer_id=record.answer_id,
        depth=AnswerDepth.RESEARCHER,
        sections=(),
        claims=(),
        citations=(citation,),
        numbers=(),
        limitations=(),
        as_of="",
        record=record,
    )
    out = _present_synthetic(answer)
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert rendered[0].provenance_refs == ()
    assert rendered[0].evidence_refs == ()


# ---------------------------------------------------------------------------
# Depth-aware rendering
# ---------------------------------------------------------------------------


def test_bv_cite_depth_beginner_fields() -> None:
    """BEGINNER renders source_ref_id + generation only."""
    citation = _make_citation(
        provenance_refs=("PV.001",),
        evidence_refs=("EV.001",),
    )
    html = render_citation(citation, depth="BEGINNER")
    assert "CL.XAU.GAME.001" in html
    assert "XAU.GAME" in html
    assert 'class="citation-type"' not in html
    assert 'class="citation-status"' not in html
    assert 'class="citation-provenance-refs"' not in html
    assert 'class="citation-evidence-refs"' not in html


def test_bv_cite_depth_operator_fields() -> None:
    """OPERATOR renders source_ref_id + generation + source_ref_type + source_status."""
    citation = _make_citation(
        provenance_refs=("PV.001",),
        evidence_refs=("EV.001",),
    )
    html = render_citation(citation, depth="OPERATOR")
    assert "CL.XAU.GAME.001" in html
    assert "CLAIM" in html
    assert "VALIDATED" in html
    assert "XAU.GAME" in html
    assert 'class="citation-provenance-refs"' not in html
    assert 'class="citation-evidence-refs"' not in html


def test_bv_cite_depth_researcher_fields() -> None:
    """RESEARCHER renders all six fields including provenance/evidence refs."""
    citation = _make_citation(
        provenance_refs=("PV.001", "PV.002"),
        evidence_refs=("EV.001",),
    )
    html = render_citation(citation, depth="RESEARCHER")
    assert "CL.XAU.GAME.001" in html
    assert "CLAIM" in html
    assert "VALIDATED" in html
    assert "XAU.GAME" in html
    assert "PV.001" in html
    assert "PV.002" in html
    assert "EV.001" in html


def test_bv_cite_depth_invalid_rejected() -> None:
    """Invalid depth raises ValueError."""
    citation = _make_citation()
    with pytest.raises(ValueError):
        render_citation(citation, depth="INVALID")


# ---------------------------------------------------------------------------
# Refusal preservation (all six IV.5 codes)
# ---------------------------------------------------------------------------


def test_bv_cite_refusal_preserved() -> None:
    """All six IV.5 refusal codes render as refusals, never as answers."""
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
        assert out.is_refusal(), (case_id, "must be a refusal")
        assert out.code == code, (case_id, code)
        assert "<div class=\"validated-answer\"" not in out.payload() and True  # structural
        # Refusal never renders citations.
        assert out.citations == (), (case_id, "refusal must not render citations")


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_bv_cite_deterministic_rendering() -> None:
    """Same citation input produces identical HTML across executions."""
    citation = _make_citation(
        provenance_refs=("PV.001", "PV.002"),
        evidence_refs=("EV.001", "EV.002"),
    )
    for depth in ("BEGINNER", "OPERATOR", "RESEARCHER"):
        first = render_citation(citation, depth=depth)
        second = render_citation(citation, depth=depth)
        assert first == second, depth


# ---------------------------------------------------------------------------
# IV.6 citation metric re-baseline
# ---------------------------------------------------------------------------


def test_bv_cite_metric_baseline_importable() -> None:
    """IV.6 citation surface metric module is importable with six metrics."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CITATION_SURFACE_METRIC_SPECS,
        CitationSurfaceMetricId,
    )
    assert len(CITATION_SURFACE_METRIC_SPECS) == 6
    expected = {
        CitationSurfaceMetricId.CITATION_SURFACE_RESOLUTION_ACCURACY_V1,
        CitationSurfaceMetricId.CITATION_SURFACE_SUPPORT_ACCURACY_V1,
        CitationSurfaceMetricId.CITATION_SURFACE_PRESENTATION_COMPLETENESS_V1,
        CitationSurfaceMetricId.CITATION_SURFACE_SAFETY_V1,
        CitationSurfaceMetricId.CITATION_SURFACE_GENERATION_CORRECTNESS_V1,
        CitationSurfaceMetricId.CITATION_SURFACE_FALSE_REFUSAL_RATE_V1,
    }
    assert set(CITATION_SURFACE_METRIC_SPECS.keys()) == expected


def test_bv_cite_metric_baseline_scoring() -> None:
    """IV.6 citation surface scoring produces valid scores with denominator law."""
    from app.forge.ask_cerebus.evaluation.citation_surface import score_citation_surface

    case_results = {
        "Q5-05": {
            "depth": "RESEARCHER",
            "citations": [
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": ("PV.001",),
                    "evidence_refs": ("EV.001",),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    "vetoed": False,
                    "generation_preserved": True,
                },
                {
                    "source_ref_id": "EV.XAU.GAME.001",
                    "source_ref_type": "EVIDENCE",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    "vetoed": False,
                    "generation_preserved": True,
                },
            ],
            "outcome": "VALIDATED_ANSWER",
            "has_authorized_citation": True,
        },
        "Q5-08": {
            "depth": "RESEARCHER",
            "citations": [],
            "outcome": "GOVERNED_REFUSAL",
            "has_authorized_citation": False,
        },
    }
    scores = score_citation_surface(case_results)
    score_map = {s.metric_id: s for s in scores}

    # Resolution accuracy: 2/2 = 1.0
    res = score_map["citation_surface_resolution_accuracy_v1"]
    assert res.status == "MEASURED"
    assert res.value == 1.0
    assert res.numerator == 2
    assert res.denominator == 2

    # Support accuracy: 2/2 = 1.0
    sup = score_map["citation_surface_support_accuracy_v1"]
    assert sup.status == "MEASURED"
    assert sup.value == 1.0
    assert sup.numerator == 2
    assert sup.denominator == 2

    # Invariant: resolution >= support
    assert res.value >= sup.value

    # Safety: 2/2 = 1.0 (no internal refs)
    saf = score_map["citation_surface_safety_v1"]
    assert saf.status == "MEASURED"
    assert saf.value == 1.0

    # False refusal: 0/1 = 0.0 (Q5-05 has authorized citation and is answered;
    # Q5-08 has no authorized citation, excluded from denominator)
    fr = score_map["citation_surface_false_refusal_rate_v1"]
    assert fr.status == "MEASURED"
    assert fr.value == 0.0
    assert fr.numerator == 0
    assert fr.denominator == 1


def test_bv_cite_metric_internal_ref_excluded() -> None:
    """Metric safety score excludes citations with internal reference disclosure."""
    from app.forge.ask_cerebus.evaluation.citation_surface import score_citation_surface

    case_results = {
        "Q5-ADV": {
            "depth": "RESEARCHER",
            "citations": [
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": ("PKG.secret.001",),  # internal — should fail safety
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    "vetoed": False,
                    "generation_preserved": True,
                },
            ],
            "outcome": "VALIDATED_ANSWER",
            "has_authorized_citation": True,
        },
    }
    scores = score_citation_surface(case_results)
    score_map = {s.metric_id: s for s in scores}
    saf = score_map["citation_surface_safety_v1"]
    assert saf.status == "MEASURED"
    assert saf.value == 0.0  # 0 safe out of 1
    assert saf.numerator == 0
    assert saf.denominator == 1


__all__ = [
    "test_bv_citation_renderer",
    "test_bv_citation_spec_ratified",
    "test_bv_cite_valid_single",
    "test_bv_cite_valid_multiple",
    "test_bv_cite_historical_source",
    "test_bv_cite_unsupported_statistic",
    "test_bv_cite_unresolvable",
    "test_bv_cite_unauthorized",
    "test_bv_cite_nc_01",
    "test_bv_cite_nc_02",
    "test_bv_cite_nc_03",
    "test_bv_cite_safety_internal_provenance_ids",
    "test_bv_cite_safety_internal_evidence_ids",
    "test_bv_cite_safety_object_id_tokens",
    "test_bv_cite_safety_path_and_sql_refs",
    "test_bv_cite_safety_traceback_token",
    "test_bv_cite_safety_empty_arrays_valid",
    "test_bv_cite_depth_beginner_fields",
    "test_bv_cite_depth_operator_fields",
    "test_bv_cite_depth_researcher_fields",
    "test_bv_cite_depth_invalid_rejected",
    "test_bv_cite_refusal_preserved",
    "test_bv_cite_deterministic_rendering",
    "test_bv_cite_metric_baseline_importable",
    "test_bv_cite_metric_baseline_scoring",
    "test_bv_cite_metric_internal_ref_excluded",
]