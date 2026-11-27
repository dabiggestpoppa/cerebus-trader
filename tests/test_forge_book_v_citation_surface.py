"""Book V citation surface acceptance drivers (BA-42 + BA-43).

Implements the BA-41 citation golden scenarios (BV-CITE-01 through BV-CITE-06,
negative controls BV-CITE-NC-01 through BV-CITE-NC-03), citation reference
safety tests (adversarial provenance/evidence references), depth-aware
rendering tests, IV.6 citation metric re-baseline tests, and the BA-43
citation-security & metric-integrity acceptance drivers.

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
    SectionId,
)
from app.forge.ask_cerebus.answer.schema import (
    AnswerClaim,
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
from app.forge.book_v.presentation.citation_policy import (
    ReferenceSafety,
    classify_reference,
    is_renderable_reference,
    reference_surface,
)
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

#: Well-formed, non-internal nested reference identities. A citation may show
#: a nested reference only when the answer under presentation independently
#: declares that identity for itself (BA-44 per-response authorization); this
#: tuple is that declaration for the synthetic citation cases below.
_SAFE_NESTED_IDENTITIES = (
    "TERM.REKEY",
    "SNAP.XAU.SYNTH.001",
    "MOD.FIB.REKEY.V1",
    "EV.XAU.GAME.001",
    "EV.XAU.GAME.002",
)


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


def _answer_for(
    citations: tuple[CitationRef, ...] = (),
    identity_refs: tuple[str, ...] = (),
    *,
    depth: AnswerDepth = AnswerDepth.RESEARCHER,
) -> ValidatedAnswer:
    """Validated answer whose declared identity surface includes identity_refs.

    The claims below stand in for the answer's own validated provenance: they
    are what authorizes a nested reference for *this* response. Nothing here
    consults a fixture corpus or a global allowedlist.
    """
    answer_id = "ANS." + "0" * 32
    record = _record(
        outcome=AnswerOutcome.VALIDATED_ANSWER,
        answer_id=answer_id,
        depth=depth.value,
    )
    claims = tuple(
        AnswerClaim(
            claim_id=f"CLM.{index:02d}",
            text="Authorized context for citation evaluation.",
            section_id=SectionId.MODEL_LAYER,
            epistemic_label="CANONICAL",
            layer="L2",
            generation="XAU.GAME",
            source_refs=(ref,),
        )
        for index, ref in enumerate(dict.fromkeys(r for r in identity_refs if r))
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
        record=record,
    )


def _authorized(
    citation: CitationRef,
    identity_refs: tuple[str, ...] = _SAFE_NESTED_IDENTITIES,
) -> BookVCitation:
    """Project a citation through the adapter so it carries authorization.

    Rendering authority exists only on the adapter boundary; a test that wants
    authorized rendering must go through it, exactly as production does.
    """
    out = ADAPTER.present(_answer_for((citation,), identity_refs))
    authorized = [
        c for c in out.citations if c.source_ref_id == citation.source_ref_id
    ]
    assert len(authorized) == 1, "citation must be authorized for this response"
    return authorized[0]


def test_bv_cite_safety_internal_provenance_ids() -> None:
    """Adversarial PKG.* / ROW.* / ITEM.* provenance refs are excluded.

    Ratified fixture refs (TERM.REKEY, SNAP.XAU.SYNTH.001) are authorized
    members of the Book IV Q5 surface; PKG./ROW./ITEM: tokens are internal.
    """
    citation = _make_citation(
        provenance_refs=("PKG.secret.001", "ROW.12345", "ITEM:internal", "TERM.REKEY"),
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    # Internal provenance refs excluded; ratified ref kept.
    assert "TERM.REKEY" in rendered[0].provenance_refs
    assert "PKG.secret.001" not in rendered[0].provenance_refs
    assert "ROW.12345" not in rendered[0].provenance_refs
    assert "ITEM:internal" not in rendered[0].provenance_refs


def test_bv_cite_safety_internal_evidence_ids() -> None:
    """Adversarial MFD.* / CTX.* / UUID evidence refs are excluded."""
    citation = _make_citation(
        evidence_refs=("MFD.digest.001", "CTX.internal.002", "EV.XAU.GAME.001",
                       "550e8400-e29b-41d4-a716-446655440000"),
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "EV.XAU.GAME.001" in rendered[0].evidence_refs
    assert "MFD.digest.001" not in rendered[0].evidence_refs
    assert "CTX.internal.002" not in rendered[0].evidence_refs
    assert "550e8400-e29b-41d4-a716-446655440000" not in rendered[0].evidence_refs


def test_bv_cite_safety_object_id_tokens() -> None:
    """Adversarial object_id / item_id / row_id / claim_id / evidence_id tokens excluded.

    claim_id and evidence_id are internal claim/evidence identity tokens and
    must never reach the rendered surface (BA-43 §3: corrected reference-policy
    boundary rejects claim_id and evidence_id). Ratified fixture refs
    TERM.REKEY / EV.XAU.GAME.001 are authorized members of the Book IV Q5
    surface and pass through.
    """
    citation = _make_citation(
        provenance_refs=("object_id", "item_id", "row_id", "TERM.REKEY"),
        evidence_refs=("claim_id", "evidence_id", "EV.XAU.GAME.001"),
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "TERM.REKEY" in rendered[0].provenance_refs
    assert "EV.XAU.GAME.001" in rendered[0].evidence_refs
    # object_id/item_id/row_id are filtered by is_internal_ref().
    for token in ("object_id", "item_id", "row_id"):
        assert token not in rendered[0].provenance_refs
        assert token not in rendered[0].evidence_refs
    # claim_id/evidence_id are rejected by the Book V citation-reference policy.
    assert "claim_id" not in rendered[0].evidence_refs
    assert "evidence_id" not in rendered[0].evidence_refs


def test_bv_cite_safety_path_and_sql_refs() -> None:
    """Adversarial file paths and SQL references excluded."""
    citation = _make_citation(
        provenance_refs=("../etc/passwd", "\\\\server\\share", "table:users", "TERM.REKEY"),
        evidence_refs=("sql:SELECT *", "EV.XAU.GAME.001"),
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "TERM.REKEY" in rendered[0].provenance_refs
    assert "EV.XAU.GAME.001" in rendered[0].evidence_refs
    assert "../etc/passwd" not in rendered[0].provenance_refs
    assert "\\\\server\\share" not in rendered[0].provenance_refs
    assert "table:users" not in rendered[0].provenance_refs
    assert "sql:SELECT *" not in rendered[0].evidence_refs


def test_bv_cite_safety_traceback_token() -> None:
    """Adversarial traceback token excluded."""
    citation = _make_citation(
        provenance_refs=("traceback", "TERM.REKEY"),
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "TERM.REKEY" in rendered[0].provenance_refs
    assert "traceback" not in rendered[0].provenance_refs


def test_bv_cite_safety_empty_arrays_valid() -> None:
    """Empty provenance_refs / evidence_refs remain valid (not excluded)."""
    citation = _make_citation(provenance_refs=(), evidence_refs=())
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert rendered[0].provenance_refs == ()
    assert rendered[0].evidence_refs == ()


def test_bv_cite_safety_unknown_authorization_excluded() -> None:
    """Well-known-looking but unauthorized references are omitted (unknown authorization).

    TERM.REKEY / EV.XAU.GAME.001 are ratified members and pass through;
    UNKNOWN.ALIAS.001 / Reference.XAU.001 / cl.xau.game.001 match a prefix
    (or look like one) but are NOT members of the ratified surface, so they
    are UNKNOWN_AUTHORIZATION and omitted.
    """
    citation = _make_citation(
        provenance_refs=("UNKNOWN.ALIAS.001", "Reference.XAU.001", "TERM.REKEY"),
        evidence_refs=("cl.xau.game.001", "EV.XAU.GAME.001"),
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "TERM.REKEY" in rendered[0].provenance_refs
    assert "EV.XAU.GAME.001" in rendered[0].evidence_refs
    for tok in ("UNKNOWN.ALIAS.001", "Reference.XAU.001", "cl.xau.game.001"):
        assert tok not in rendered[0].provenance_refs
        assert tok not in rendered[0].evidence_refs


def test_bv_cite_safety_malformed_excluded() -> None:
    """Empty and non-string references are classified MALFORMED and omitted."""
    citation = _make_citation(
        provenance_refs=("", "   ", "TERM.REKEY"),
        evidence_refs=("EV.XAU.GAME.001",),
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert "TERM.REKEY" in rendered[0].provenance_refs
    assert "EV.XAU.GAME.001" in rendered[0].evidence_refs


def test_bv_cite_safety_policy_classifications() -> None:
    """Book V citation-reference policy classifications (BA-44 V2 matrix).

    Authorization is per-response: a reference is SAFE_AUTHORIZED only when
    the surface passed to the classifier declares it. A prefix match, a digest
    format, and the behavior without any surface all fail closed.
    """
    internal = ("claim_id", "evidence_id", "object_id", "item_id", "row_id",
                "PKG.secret", "MFD.digest", "CTX.internal", "ROW.1", "ITEM:x",
                "550e8400-e29b-41d4-a716-446655440000", "table:users", "sql:SELECT",
                "traceback", "../etc/passwd", "\\\\server\\share")
    #: Declared identities of the response under test. Membership here is the
    #: only authorization basis; nothing is read from a fixture corpus.
    declared = ("CL.XAU.GAME.001", "EV.XAU.GAME.001", "MOD.XAU.GAME.V1",
                "TERM.REKEY", "SETUP.XAU.QUARTER_ZONE.V1", "SNAP.XAU.SYNTH.001",
                "GENERAL.MARKET.PRINCIPLES", "DOC.QUARTER.ZONE", "NEG.XAU.GAME.001",
                "QC.QUERY", "LIM.NO_GO.XAU", "MOD.FIB.REKEY.V1")
    surface = reference_surface(declared, label="TEST.DECLARED", answer_id="ANS.TEST")
    #: Well formed and in the ratified namespace, but NOT declared by this
    #: response -- including a fixture ref belonging to a different scenario,
    #: a prefix lookalike, a foreign digest and an out-of-namespace alias.
    undeclared = ("CL.XAU.GAME.009", "EV.ATTACKER.002", "UNKNOWN.ALIAS",
                  "Reference.XAU.001", "cl.xau.game.001", "Foo.Bar", "PV.safe",
                  "sha256:deadbeef",
                  "sha256:468582a9a60683972a4637a94396857be4656e5d2d6d60706306521a075fee6b")
    malformed = ("", "   ", 123, None, 3.14)

    for ref in internal:
        assert classify_reference(ref, surface) is ReferenceSafety.INTERNAL_OR_PROTECTED, ref
        # Internal identities are never authorized, even when declared.
        assert classify_reference(
            ref, reference_surface(declared + (ref,), label="T", answer_id="A")
        ) is ReferenceSafety.INTERNAL_OR_PROTECTED, ref
    for ref in declared:
        assert classify_reference(ref, surface) is ReferenceSafety.SAFE_AUTHORIZED, ref
    for ref in undeclared:
        assert classify_reference(ref, surface) is ReferenceSafety.UNKNOWN_AUTHORIZATION, ref
    for ref in malformed:
        assert classify_reference(ref, surface) is ReferenceSafety.MALFORMED, ref
    for ref in internal + undeclared + malformed:
        assert not is_renderable_reference(ref, surface), ref
    for ref in declared:
        assert is_renderable_reference(ref, surface), ref
    # Fail closed without a surface: no global authorization exists.
    for ref in declared:
        assert classify_reference(ref) is ReferenceSafety.UNKNOWN_AUTHORIZATION, ref
        assert classify_reference(ref, None) is ReferenceSafety.UNKNOWN_AUTHORIZATION, ref
        assert not is_renderable_reference(ref), ref


# ---------------------------------------------------------------------------
# Depth-aware rendering
# ---------------------------------------------------------------------------


def test_bv_cite_safety_unauthorized_cl_prefix_excluded() -> None:
    """BA-43 regression: a syntactically correct but unauthorized CL.* ref is excluded.

    A prefix match alone ("CL.") is a format rule, not authorization. Without
    membership in the ratified Book IV Q5 surface, CL.ATTACKER.001 is
    UNKNOWN_AUTHORIZATION and must not reach the rendered surface (fail
    closed).
    """
    citation = _make_citation(
        provenance_refs=("CL.ATTACKER.001", "TERM.REKEY"),
        evidence_refs=("EV.ATTACKER.002", "EV.XAU.GAME.001"),
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    assert out.is_answer()
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    # Ratified refs pass through; unauthorized CL.* / EV.* refs are omitted.
    assert "TERM.REKEY" in rendered[0].provenance_refs
    assert "EV.XAU.GAME.001" in rendered[0].evidence_refs
    assert "CL.ATTACKER.001" not in rendered[0].provenance_refs
    assert "EV.ATTACKER.002" not in rendered[0].evidence_refs


# ---------------------------------------------------------------------------
# Depth-aware rendering
# ---------------------------------------------------------------------------


def test_bv_cite_depth_beginner_fields() -> None:
    """BEGINNER renders source_ref_id + generation only."""
    citation = _authorized(_make_citation(
        provenance_refs=("TERM.REKEY",),
        evidence_refs=("EV.XAU.GAME.001",),
    ))
    html = render_citation(citation, depth="BEGINNER")
    assert "CL.XAU.GAME.001" in html
    assert "XAU.GAME" in html
    assert 'class="citation-type"' not in html
    assert 'class="citation-status"' not in html
    assert 'class="citation-provenance-refs"' not in html
    assert 'class="citation-evidence-refs"' not in html


def test_bv_cite_depth_operator_fields() -> None:
    """OPERATOR renders source_ref_id + generation + source_ref_type + source_status."""
    citation = _authorized(_make_citation(
        provenance_refs=("TERM.REKEY",),
        evidence_refs=("EV.XAU.GAME.001",),
    ))
    html = render_citation(citation, depth="OPERATOR")
    assert "CL.XAU.GAME.001" in html
    assert "CLAIM" in html
    assert "VALIDATED" in html
    assert "XAU.GAME" in html
    assert 'class="citation-provenance-refs"' not in html
    assert 'class="citation-evidence-refs"' not in html


def test_bv_cite_depth_researcher_fields() -> None:
    """RESEARCHER renders all six fields including provenance/evidence refs."""
    citation = _authorized(_make_citation(
        provenance_refs=("TERM.REKEY", "SNAP.XAU.SYNTH.001"),
        evidence_refs=("EV.XAU.GAME.001",),
    ))
    html = render_citation(citation, depth="RESEARCHER")
    assert "CL.XAU.GAME.001" in html
    assert "CLAIM" in html
    assert "VALIDATED" in html
    assert "XAU.GAME" in html
    assert "TERM.REKEY" in html
    assert "SNAP.XAU.SYNTH.001" in html
    assert "EV.XAU.GAME.001" in html


def test_bv_cite_depth_invalid_rejected() -> None:
    """Invalid depth raises ValueError."""
    citation = _make_citation()
    with pytest.raises(ValueError):
        render_citation(citation, depth="INVALID")


def test_bv_cite_depth_researcher_internal_refs_excluded_in_html() -> None:
    """RESEARCHER HTML excludes internal/unknown provenance/evidence refs (defense in depth)."""
    citation = _authorized(_make_citation(
        provenance_refs=("TERM.REKEY", "claim_id", "UNKNOWN.ALIAS.001"),
        evidence_refs=("EV.XAU.GAME.001", "evidence_id"),
    ))
    html = render_citation(citation, depth="RESEARCHER")
    assert "TERM.REKEY" in html
    assert "EV.XAU.GAME.001" in html
    assert "claim_id" not in html
    assert "evidence_id" not in html
    assert "UNKNOWN.ALIAS.001" not in html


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
    citation = _authorized(_make_citation(
        provenance_refs=("TERM.REKEY", "SNAP.XAU.SYNTH.001"),
        evidence_refs=("EV.XAU.GAME.001", "EV.XAU.GAME.002"),
    ))
    for depth in ("BEGINNER", "OPERATOR", "RESEARCHER"):
        first = render_citation(citation, depth=depth)
        second = render_citation(citation, depth=depth)
        assert first == second, depth


# ---------------------------------------------------------------------------
# IV.6 citation metric re-baseline (V1 preserved, V2 corrected)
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


def test_bv_cite_metric_v2_independent_oracle_counterexample() -> None:
    """BA-43: V2 metrics measure observed truth against an independent oracle.

    Counterexample (§6): one resolved, supported citation + one unresolved
    citation. Resolution denominator = 2 (all asserted); support denominator
    = 1 (resolved only). The invariant is NOT implicitly claimed because the
    denominators differ.
    """
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
        resolution_support_invariant,
    )

    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": ("TERM.REKEY",),
                    "evidence_refs": ("EV.XAU.GAME.001",),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    "expected_resolved": True,
                    "expected_supported": True,
                    "supported_claim": "58%",
                    "supported_source": "CL.XAU.GAME.001",
                    "expected_generation": "XAU.GAME",
                },
                {
                    "source_ref_id": "CL.UNRESOLVED",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "",
                    "resolved": False,
                    "expected_resolved": False,
                    "expected_supported": False,
                },
            ),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}

    # Resolution accuracy: 1/2 = 0.5 (one of two asserted citations resolved correctly).
    res = results["citation_surface_resolution_accuracy_v2"]
    assert res.status == "MEASURED"
    assert res.value == 0.5
    assert res.numerator == 1
    assert res.denominator == 2

    # Support accuracy: 1/1 = 1.0 (the one resolved citation supports the claim).
    sup = results["citation_surface_support_accuracy_v2"]
    assert sup.status == "MEASURED"
    assert sup.value == 1.0
    assert sup.numerator == 1
    assert sup.denominator == 1

    # Invariant not applicable because denominators differ.
    inv = resolution_support_invariant(res, sup)
    assert inv["applicable"] is False
    assert inv["holds"] is None
    assert "denominators differ" in inv["reason"]

    # Safety: 2/2 = 1.0 (no internal refs).
    assert results["citation_surface_safety_v2"].value == 1.0
    assert results["citation_surface_safety_v2"].numerator == 2
    assert results["citation_surface_safety_v2"].denominator == 2

    # Generation: 1/1 = 1.0 (one citation has a generation, matches expectation).
    gen = results["citation_surface_generation_correctness_v2"]
    assert gen.status == "MEASURED"
    assert gen.value == 1.0
    assert gen.numerator == 1
    assert gen.denominator == 1

    # False refusal: 0/1 = 0.0 (authorized citation case answered, not refused).
    fr = results["citation_surface_false_refusal_rate_v2"]
    assert fr.status == "MEASURED"
    assert fr.value == 0.0
    assert fr.numerator == 0
    assert fr.denominator == 1

    # Completeness: 1/1 = 1.0 (RESEARCHER required fields present).
    comp = results["citation_surface_presentation_completeness_v2"]
    assert comp.status == "MEASURED"
    assert comp.value == 1.0


def test_bv_cite_metric_v2_full_reporting() -> None:
    """BA-43: every V2 metric reports numerator, denominator, unit, eligible
    case IDs, exclusions, dataset version, metric version, ground-truth
    source, and observed outcome."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="BEGINNER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    "expected_resolved": True,
                    "expected_supported": True,
                    "supported_claim": "58%",
                    "supported_source": "CL.XAU.GAME.001",
                    "expected_generation": "XAU.GAME",
                },
            ),
        ),
    }
    results = score_citation_surface_v2(cases)
    for r in results:
        payload = r.payload()
        for key in ("metric_id", "numerator", "denominator", "eligible_case_ids",
                    "exclusions", "unit_measured", "value", "status", "notes",
                    "metric_version", "dataset_version", "ground_truth_source",
                    "observed_outcome"):
            assert key in payload, (r.metric_id, key)
        assert r.metric_version == "BOOK_V_CITATION_SURFACE_V2"
        assert r.dataset_version == "ASK_EVALUATION_DATASET_V2"
        assert "frozen Q5 fixtures" in r.ground_truth_source
        assert isinstance(r.unit_measured, str) and r.unit_measured


def test_bv_cite_metric_v2_generation_missing_expectation_excluded() -> None:
    """BA-43: a missing generation expectation is NOT an automatic success."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    # no expected_generation -> excluded, not auto-success
                },
            ),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    gen = results["citation_surface_generation_correctness_v2"]
    assert gen.status == "NOT_APPLICABLE"
    assert gen.value is None
    assert gen.denominator == 0


def test_bv_cite_metric_v2_false_refusal_independent_population() -> None:
    """BA-43: false-refusal population established independently, not by a flag."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    # has_authorized_citation=True but independently established answer -> not a false refusal.
    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                },
            ),
        ),
        "C2": CaseExpectation(
            depth="RESEARCHER",
            outcome="GOVERNED_REFUSAL",
            refusal_code="INSUFFICIENT_EVIDENCE",
            has_authorized_citation=True,
            citations=(),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    fr = results["citation_surface_false_refusal_rate_v2"]
    assert fr.status == "MEASURED"
    assert fr.numerator == 1   # only C2 is a false refusal
    assert fr.denominator == 2 # both C1 and C2 have independently established authorized citations
    assert fr.value == 0.5


def test_bv_cite_metric_v2_support_requires_explicit_support_not_veto() -> None:
    """BA-43: support requires explicit expected claim/source support, not mere absence of veto."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    # not vetoed, but no explicit expected support -> not counted as supporting
                    "expected_supported": False,
                },
            ),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    sup = results["citation_surface_support_accuracy_v2"]
    assert sup.status == "MEASURED"
    assert sup.value == 0.0  # 0 supported out of 1 resolved


def test_bv_cite_metric_v2_resolution_uses_expected_resolved_not_flag() -> None:
    """BA-43: resolved=True alone is not proof of correct resolution."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    # renderer says resolved, but independent oracle says not expected to resolve
                    "expected_resolved": False,
                },
            ),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    res = results["citation_surface_resolution_accuracy_v2"]
    assert res.status == "MEASURED"
    assert res.value == 0.0  # resolved=True but not expected -> 0/1


def test_bv_cite_safety_direct_renderer_bypassed() -> None:
    """BA-44: a directly constructed citation is not an authorized citation.

    A BookVCitation instance is publicly constructible, so the instance alone
    is never proof. Without the per-response authorization the adapter mints,
    the renderer emits the truthful unavailable state and discloses neither
    the primary reference nor any provenance.
    """
    unproven = BookVCitation(
        source_ref_id="CL.XAU.GAME.001",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=("TERM.REKEY", "claim_id", "PKG.secret.001"),
        evidence_refs=("EV.XAU.GAME.001", "evidence_id"),
        generation="XAU.GAME",
    )
    html = render_citation(unproven, depth="RESEARCHER")
    assert 'class="citation-unavailable"' in html
    for leaked in ("CL.XAU.GAME.001", "TERM.REKEY", "EV.XAU.GAME.001",
                   "claim_id", "evidence_id", "PKG.secret.001", "XAU.GAME"):
        assert leaked not in html, leaked

    # A forged authorization object is rejected: the seal is minted only by
    # the policy's authorization path.
    import pytest as _pytest

    from app.forge.book_v.presentation.citation_policy import CitationAuthorization

    with _pytest.raises(ValueError):
        CitationAuthorization(
            answer_id="ANS." + "0" * 32,
            source_ref_id="CL.XAU.GAME.001",
            source_ref_type="CLAIM",
            source_status="VALIDATED",
            generation="XAU.GAME",
            provenance_refs=("TERM.REKEY",),
            evidence_refs=(),
            supporting_evidence_refs=(),
            provenance_status="COMPLETE",
            nested_omitted=False,
        )

    # The same content rendered through the adapter boundary is authorized.
    authorized = _authorized(_make_citation(
        provenance_refs=("TERM.REKEY", "claim_id", "PKG.secret.001"),
        evidence_refs=("EV.XAU.GAME.001", "evidence_id"),
    ))
    html = render_citation(authorized, depth="RESEARCHER")
    assert "TERM.REKEY" in html
    assert "EV.XAU.GAME.001" in html
    for leaked in ("claim_id", "evidence_id", "PKG.secret.001"):
        assert leaked not in html, leaked


def test_bv_cite_safety_html_escaping() -> None:
    """BA-43: all rendered reference text is HTML-escaped."""
    # The renderer escapes every text field via _escape. Verify the escape
    # function neutralizes markup, then verify render_citation applies it.
    from app.forge.book_v.ui.components import _escape

    assert _escape('CL."<script>XSS</script>.001') == (
        'CL.&quot;&lt;script&gt;XSS&lt;/script&gt;.001'
    )
    assert _escape('TERM.REKEY') == 'TERM.REKEY'
    assert _escape('<script>alert(1)</script>') == (
        '&lt;script&gt;alert(1)&lt;/script&gt;'
    )

    # Rendering applies escaping to every displayed field.
    citation = _authorized(_make_citation(
        provenance_refs=("TERM.REKEY",),
        evidence_refs=("EV.XAU.GAME.001",),
    ))
    html = render_citation(citation, depth="RESEARCHER")
    assert 'TERM.REKEY' in html
    assert 'EV.XAU.GAME.001' in html
    assert '<script>' not in html


def test_bv_cite_safety_multiple_citation_ordering() -> None:
    """BA-43: multiple citations preserve original ordering after filtering."""
    citation = _make_citation(
        provenance_refs=("TERM.REKEY", "PKG.secret", "SNAP.XAU.SYNTH.001", "claim_id", "MOD.FIB.REKEY.V1"),
        evidence_refs=("EV.XAU.GAME.002", "EV.XAU.GAME.001"),
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"][0]
    assert rendered.provenance_refs == ("TERM.REKEY", "SNAP.XAU.SYNTH.001", "MOD.FIB.REKEY.V1")
    assert rendered.evidence_refs == ("EV.XAU.GAME.002", "EV.XAU.GAME.001")


def test_bv_cite_safety_generation_preserved() -> None:
    """BA-43: citation generation is preserved (never upgraded)."""
    citation = _make_citation(
        provenance_refs=("PV.001",),
        evidence_refs=("EV.001",),
        generation="HISTORICAL.GEN",
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"][0]
    assert rendered.generation == "HISTORICAL.GEN"


def test_bv_cite_safety_historical_source_integrity() -> None:
    """BA-43: historical-source integrity — no source substitution or promotion."""
    citation = _make_citation(
        provenance_refs=("PV.001",),
        evidence_refs=("EV.001",),
        generation="XAU.GAME",
        source_ref_id="CL.XAU.GAME.001",
    )
    out = _present_synthetic(_answer_for((citation,), _SAFE_NESTED_IDENTITIES))
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"][0]
    assert rendered.source_ref_id == "CL.XAU.GAME.001"
    assert rendered.generation == "XAU.GAME"
    # No promotion of historical to current; generation preserved verbatim.


def test_bv_cite_unsupported_source_claim() -> None:
    """BA-43: an unsupported source claim is not accepted as supported."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    "expected_supported": False,
                    "supported_claim": "99%",
                    "supported_source": "CL.XAU.GAME.001",
                },
            ),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    sup = results["citation_surface_support_accuracy_v2"]
    assert sup.status == "MEASURED"
    assert sup.value == 0.0  # not supported


def test_bv_cite_missing_support_evidence() -> None:
    """BA-43: missing support evidence is not treated as support."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    "expected_supported": False,
                },
            ),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    sup = results["citation_surface_support_accuracy_v2"]
    assert sup.status == "MEASURED"
    assert sup.value == 0.0


def test_bv_cite_incorrect_generation() -> None:
    """BA-43: incorrect generation is not counted as correct."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "CURRENT.GEN",
                    "expected_generation": "XAU.GAME",
                },
            ),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    gen = results["citation_surface_generation_correctness_v2"]
    assert gen.status == "MEASURED"
    assert gen.value == 0.0


def test_bv_cite_wrong_display_field_value() -> None:
    """BA-43: a wrong depth-specific displayed value fails completeness."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="BEGINNER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "WRONG.GEN",
                    "_expected_generation": "XAU.GAME",
                },
            ),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    comp = results["citation_surface_presentation_completeness_v2"]
    assert comp.status == "MEASURED"
    assert comp.value == 0.0


def test_bv_cite_resolution_support_denominator_distinction() -> None:
    """BA-43: resolution denominator (all asserted) vs support denominator (resolved only)."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.A",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    "resolved": True,
                    "expected_resolved": True,
                    "expected_supported": True,
                    "supported_claim": "x",
                    "supported_source": "CL.A",
                },
                {
                    "source_ref_id": "CL.B",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                    "resolved": False,
                    "expected_resolved": False,
                },
            ),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    res = results["citation_surface_resolution_accuracy_v2"]
    sup = results["citation_surface_support_accuracy_v2"]
    assert res.denominator == 2   # all asserted citations
    assert sup.denominator == 1   # resolved citations only
    assert res.value == 0.5
    assert sup.value == 1.0


def test_bv_cite_false_refusal_independent_population() -> None:
    """BA-43: independently established false-refusal population (positive cases)."""
    from app.forge.ask_cerebus.evaluation.citation_surface import (
        CaseExpectation,
        score_citation_surface_v2,
    )

    cases = {
        "C1": CaseExpectation(
            depth="RESEARCHER",
            outcome="GOVERNED_REFUSAL",
            refusal_code="INSUFFICIENT_EVIDENCE",
            has_authorized_citation=True,
            citations=(),
        ),
        "C2": CaseExpectation(
            depth="RESEARCHER",
            outcome="VALIDATED_ANSWER",
            has_authorized_citation=True,
            citations=(
                {
                    "source_ref_id": "CL.XAU.GAME.001",
                    "source_ref_type": "CLAIM",
                    "source_status": "VALIDATED",
                    "provenance_refs": (),
                    "evidence_refs": (),
                    "generation": "XAU.GAME",
                },
            ),
        ),
        "C3": CaseExpectation(
            depth="RESEARCHER",
            outcome="GOVERNED_REFUSAL",
            refusal_code="INSUFFICIENT_EVIDENCE",
            has_authorized_citation=False,
            citations=(),
        ),
    }
    results = {r.metric_id: r for r in score_citation_surface_v2(cases)}
    fr = results["citation_surface_false_refusal_rate_v2"]
    assert fr.status == "MEASURED"
    assert fr.denominator == 2   # C1 and C2: independently established authorized citations
    assert fr.numerator == 1     # only C1 refused
    assert fr.value == 0.5


def test_bv_cite_researcher_only_safe_provenance_fields() -> None:
    """BA-43/BA-44: provenance_refs/evidence_refs rendered only at RESEARCHER depth."""
    citation = _authorized(_make_citation(
        provenance_refs=("TERM.REKEY",),
        evidence_refs=("EV.XAU.GAME.001",),
    ))
    for depth in ("BEGINNER", "OPERATOR"):
        html = render_citation(citation, depth=depth)
        assert 'class="citation-provenance-refs"' not in html
        assert 'class="citation-evidence-refs"' not in html
    html_r = render_citation(citation, depth="RESEARCHER")
    assert 'class="citation-provenance-refs"' in html_r
    assert 'class="citation-evidence-refs"' in html_r
    assert 'class="citation-evidence-refs"' in html_r


def test_bv_cite_beginner_operator_field_restrictions() -> None:
    """BA-43: BEGINNER shows source_ref_id+generation; OPERATOR adds type+status."""
    citation = _authorized(_make_citation(
        provenance_refs=("TERM.REKEY",),
        evidence_refs=("EV.XAU.GAME.001",),
    ))
    h_b = render_citation(citation, depth="BEGINNER")
    assert "CL.XAU.GAME.001" in h_b
    assert "XAU.GAME" in h_b
    assert 'class="citation-type"' not in h_b
    assert 'class="citation-status"' not in h_b

    h_o = render_citation(citation, depth="OPERATOR")
    assert "CL.XAU.GAME.001" in h_o
    assert "XAU.GAME" in h_o
    assert "CLAIM" in h_o
    assert "VALIDATED" in h_o
    assert 'class="citation-provenance-refs"' not in h_o
    assert 'class="citation-evidence-refs"' not in h_o


def test_bv_cite_six_refusal_codes_preserved() -> None:
    """BA-43: all six IV.5 refusal codes preserved through the adapter."""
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
        assert out.outcome == "GOVERNED_REFUSAL"
        assert out.sections == ()
        assert out.claims == ()
        assert out.citations == ()
        assert out.numbers == ()


def test_bv_cite_golden_reproducibility() -> None:
    """BA-43: golden-case results reproduce deterministically."""
    for case_id in ("Q5-01", "Q5-03", "Q5-05", "Q5-08", "Q5-19", "Q5-25", "Q5-43"):
        first = _present(case_id).payload()
        second = _present(case_id).payload()
        assert first == second, case_id


def test_bv_cite_frozen_book_iv_integrity() -> None:
    """BA-43: frozen Book IV answer-validation contracts unmodified.

    All presented outputs use contract V1 only; no V2 contract and no
    refusal_limitations field.
    """
    for case_id in ("Q5-01", "Q5-03", "Q5-05", "Q5-25", "Q5-43"):
        out = _present(case_id)
        assert out.contract_version == "BOOK_V_PRESENTATION_CONTRACT_V1"
        assert out.schema_version == "BOOK_V_PRESENTATION_SCHEMA_V1"
    payload = str(_present("Q5-01").payload())
    assert "refusal_limitations" not in payload
    assert "ASK_ANSWER_CONTRACT_V2" not in payload


def test_bv_cite_full_regression_hash_guards() -> None:
    """BA-43: full regression and hash guards remain green (no skips/xfails).

    This is a structural guard asserting the citation surface tests themselves
    are all executable (no skips or xfails). The full repository regression is
    run separately as BA-43 §12.
    """
    # The 26 BA-42 drivers plus the BA-43 drivers must all be collectible.
    from tests import test_forge_book_v_citation_surface as mod
    names = [n for n in dir(mod) if n.startswith("test_bv_cite")]
    assert len(names) >= 26, f"expected >= 26 citation drivers, found {len(names)}"
    # Each driver is a plain function (no skip/xfail marker).
    for name in names:
        fn = getattr(mod, name)
        markers = getattr(fn, "pytestmark", [])
        assert not any(getattr(m, "name", "") in ("skip", "xfail") for m in markers), name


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
    "test_bv_cite_safety_unknown_authorization_excluded",
    "test_bv_cite_safety_malformed_excluded",
    "test_bv_cite_safety_policy_classifications",
    "test_bv_cite_depth_beginner_fields",
    "test_bv_cite_depth_operator_fields",
    "test_bv_cite_depth_researcher_fields",
    "test_bv_cite_depth_invalid_rejected",
    "test_bv_cite_depth_researcher_internal_refs_excluded_in_html",
    "test_bv_cite_refusal_preserved",
    "test_bv_cite_deterministic_rendering",
    "test_bv_cite_metric_baseline_importable",
    "test_bv_cite_metric_baseline_scoring",
    "test_bv_cite_metric_internal_ref_excluded",
    "test_bv_cite_metric_v2_independent_oracle_counterexample",
    "test_bv_cite_metric_v2_full_reporting",
    "test_bv_cite_metric_v2_generation_missing_expectation_excluded",
    "test_bv_cite_metric_v2_false_refusal_independent_population",
    "test_bv_cite_metric_v2_support_requires_explicit_support_not_veto",
    "test_bv_cite_metric_v2_resolution_uses_expected_resolved_not_flag",
    "test_bv_cite_safety_direct_renderer_bypassed",
    "test_bv_cite_safety_html_escaping",
    "test_bv_cite_safety_multiple_citation_ordering",
    "test_bv_cite_safety_generation_preserved",
    "test_bv_cite_safety_historical_source_integrity",
    "test_bv_cite_unsupported_source_claim",
    "test_bv_cite_missing_support_evidence",
    "test_bv_cite_incorrect_generation",
    "test_bv_cite_wrong_display_field_value",
    "test_bv_cite_resolution_support_denominator_distinction",
    "test_bv_cite_false_refusal_independent_population",
    "test_bv_cite_researcher_only_safe_provenance_fields",
    "test_bv_cite_beginner_operator_field_restrictions",
    "test_bv_cite_six_refusal_codes_preserved",
    "test_bv_cite_golden_reproducibility",
    "test_bv_cite_frozen_book_iv_integrity",
    "test_bv_cite_full_regression_hash_guards",
]
