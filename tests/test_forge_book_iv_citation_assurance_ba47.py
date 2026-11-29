"""BA-47: Citation boundary exit -- authority downgrade repair.

Targeted negative controls proving a current answer never degrades to the
legacy V2 derivation merely because its authority sidecar is empty, stripped,
rejected or malformed:

1. Removed current authority -> fail closed.
2. Foreign authority records -> fail closed.
3. Rejected authority records (type / status / generation / contract
   mismatch) -> refused, never silently repaired.
4. Explicit legacy ingestion (empty contract) -> legacy V2 derivation,
   no completeness claim (positive control).
5. Alias-only membership -> a digest of another source is not authorized
   as this citation's nested provenance.
6. Restricted exposure -> internal/protected tokens never authorize.
7. Wrong-generation evidence -> refused, never promoted.
8. Misleading completeness -> a stripped current answer renders no
   completeness indicator at all.

No skips, no xfails, no assertion-free drivers, no fixture-driven runtime
authorization. IV.2 and IV.3 are not reopened. No new evaluation version.

The corrected expectations below replace the defective legacy positive
control that BA-46's `test_ba46_sidecar_absent_legacy_no_completeness`
used; that test is split into
`test_ba47_current_authority_removed_fails_closed` and
`test_ba47_genuine_legacy_keeps_v2_derivation` in the BA-46 test file.
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import replace
from pathlib import Path

from app.forge.ask_cerebus.answer import validate_answer
from app.forge.ask_cerebus.answer.citation_authority import (
    CITATION_AUTHORITY_CONTRACT_V1,
    PROVENANCE_INCOMPLETE,
    build_citation_authority,
    source_identity_digest,
)
from app.forge.ask_cerebus.answer.resolution import PackageIndex
from app.forge.ask_cerebus.answer.schema import CitationRef, ValidatedAnswer
from app.forge.book_v.presentation.adapter import PresentationAdapter
from app.forge.book_v.presentation.citation_policy import (
    answer_reference_surface,
    authorize_citation,
    classify_reference,
    provenance_digest,
    ReferenceSafety,
)
from app.forge.book_v.ui.components import render_interface_response

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    "q5_scenarios_ba47",
    ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
)
assert _spec is not None and _spec.loader is not None
_q5 = importlib.util.module_from_spec(_spec)
sys.modules["q5_scenarios_ba47"] = _q5
_spec.loader.exec_module(_q5)

Q5_CASES = {scenario.id: scenario for scenario in _q5.cases()}
ADAPTER = PresentationAdapter()


def _dto(case_id: str) -> ValidatedAnswer:
    case = Q5_CASES[case_id]
    return validate_answer(case.draft, case.package)


# ---------------------------------------------------------------------------
# 1. Removed current authority fails closed
# ---------------------------------------------------------------------------


def test_ba47_removed_current_authority_fails_closed() -> None:
    """A current answer with its sidecar removed is not authorized at all.

    Covers "removed current authority" and "empty current authority":
    an empty sidecar tuple on a current contract is still missing
    authority, and missing authority is not permission.
    """
    dto = replace(_dto("Q5-05"), citation_authority=())
    assert dto.citation_authority_contract == CITATION_AUTHORITY_CONTRACT_V1

    surface = answer_reference_surface(dto)
    assert surface.citation_authority == ()
    for citation in dto.citations:
        decision = authorize_citation(citation, surface)
        assert decision.authorized is False, citation.source_ref_id
        assert decision.reason == "no_upstream_authority"
        assert decision.provenance_status == ""

    # No citation projects, so no completeness indicator can be rendered.
    response = ADAPTER.present(dto)
    assert response.citations == ()


# ---------------------------------------------------------------------------
# 2. Foreign authority records fail closed
# ---------------------------------------------------------------------------


def test_ba47_foreign_authority_records_fail_closed() -> None:
    """Replacing every record with records of another answer fails closed.

    Filtering the invalid (foreign-answer) records leaves an empty surface
    that must NOT activate legacy authorization.
    """
    base = _dto("Q5-05")
    foreign = _dto("Q5-06")
    transplanted = replace(base, citation_authority=foreign.citation_authority)
    surface = answer_reference_surface(transplanted)

    for citation in base.citations:
        assert surface.authority_for(citation.source_ref_id) is None
        decision = authorize_citation(citation, surface)
        assert decision.authorized is False, citation.source_ref_id
        assert decision.reason == "no_upstream_authority"

    response = ADAPTER.present(transplanted)
    assert response.citations == ()


# ---------------------------------------------------------------------------
# 3. Rejected authority records are refused, never repaired
# ---------------------------------------------------------------------------


def test_ba47_rejected_authority_records_refused() -> None:
    """A sidecar record that disagrees with the citation is refused.

    Type, status, generation and contract mismatches each produce a distinct
    refusal reason; none falls back to legacy or to local derivation.
    """
    base = _dto("Q5-05")
    citation = base.citations[0]
    surface = answer_reference_surface(base)
    assert surface.authority_for(citation.source_ref_id) is not None

    def record_with(**changes) -> tuple:
        return tuple(
            replace(record, **changes)
            if record.source_ref_id == citation.source_ref_id
            else record
            for record in base.citation_authority
        )

    cases = (
        ("authority_type_mismatch", dict(source_ref_type="MODEL")),
        ("authority_status_mismatch", dict(source_status="SUPERSEDED")),
        ("authority_generation_mismatch", dict(generation="FIB.ORIGINAL")),
        ("unsupported_authority_contract", dict(contract_version="UNKNOWN")),
    )
    for reason, changes in cases:
        rejected = replace(base, citation_authority=record_with(**changes))
        decision = authorize_citation(
            citation, answer_reference_surface(rejected)
        )
        assert decision.authorized is False, (reason, decision.reason)
        assert decision.reason == reason, (reason, decision.reason)

    # Agreeing on every field is still authorized.
    assert authorize_citation(citation, surface).authorized is True


# ---------------------------------------------------------------------------
# 4. Explicit legacy ingestion keeps the V2 derivation (positive control)
# ---------------------------------------------------------------------------


def test_ba47_explicit_legacy_ingestion_keeps_v2_derivation() -> None:
    """A DTO with no authority contract takes the legacy path, no claim."""

    dto = replace(
        _dto("Q5-05"),
        citation_authority=(),
        citation_authority_contract="",
    )
    assert dto.citation_authority_contract == ""

    decision = authorize_citation(dto.citations[0], answer_reference_surface(dto))
    assert decision.authorized is True
    assert decision.reason == "authorized_for_response_legacy"
    assert decision.provenance_status == ""
    assert decision.supporting_evidence_refs == ()


# ---------------------------------------------------------------------------
# 5. Alias-only membership is refused
# ---------------------------------------------------------------------------


def test_ba47_alias_only_membership_refused() -> None:
    """A digest of another source is an alias, not this citation's binding."""

    surface = answer_reference_surface(_dto("Q5-05"))
    own = provenance_digest("CL.XAU.GAME.001")
    alias = provenance_digest("TERM.REKEY")

    assert surface.authorizes_nested(own, citation_source_ref_id="CL.XAU.GAME.001")
    assert not surface.authorizes_nested(
        alias, citation_source_ref_id="CL.XAU.GAME.001"
    )

    citation = CitationRef(
        source_ref_id="CL.XAU.GAME.001",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=(alias,),
        generation="XAU.GAME",
    )
    record = build_citation_authority(
        index=PackageIndex.build(Q5_CASES["Q5-05"].package),
        prepared=(),
        citations=(citation,),
        answer_id="ANS.test",
    )[0]
    assert record.provenance_refs == ()
    assert record.withheld_count == 1
    assert record.provenance_status == PROVENANCE_INCOMPLETE


# ---------------------------------------------------------------------------
# 6. Restricted exposure: internal tokens never authorize
# ---------------------------------------------------------------------------


def test_ba47_restricted_exposure_refused() -> None:
    """Internal and protected identities are never authorized for this response."""

    surface = answer_reference_surface(_dto("Q5-05"))
    for ref in ("claim_id", "evidence_id", "object_id", "PKG.secret", "ROW.42"):
        assert classify_reference(ref, surface) is ReferenceSafety.INTERNAL_OR_PROTECTED
        assert not surface.authorizes_nested(
            ref, citation_source_ref_id="CL.XAU.GAME.001"
        )


# ---------------------------------------------------------------------------
# 7. Wrong-generation evidence is refused, never promoted
# ---------------------------------------------------------------------------


def test_ba47_wrong_generation_refused() -> None:
    """A citation promoted to another generation is dropped, not repaired."""

    base = _dto("Q5-05")
    wrong = replace(
        base,
        citations=tuple(
            replace(c, generation="FIB.ORIGINAL")
            if c.source_ref_id == "CL.XAU.GAME.001"
            else c
            for c in base.citations
        ),
    )
    response = ADAPTER.present(wrong)
    assert "CL.XAU.GAME.001" not in {
        citation.source_ref_id for citation in response.citations
    }
    html = render_interface_response(response)
    assert "FIB.ORIGINAL" not in html


# ---------------------------------------------------------------------------
# 8. Misleading completeness is prevented
# ---------------------------------------------------------------------------


def test_ba47_misleading_completeness_prevented() -> None:
    """A stripped current answer renders no completeness indicator."""

    dto = replace(_dto("Q5-05"), citation_authority=())
    decision = authorize_citation(dto.citations[0], answer_reference_surface(dto))
    assert decision.authorized is False
    assert decision.provenance_status == ""

    response = ADAPTER.present(dto)
    assert response.citations == ()
    # No citation block reaches the consumer surface at all.
    assert 'class="citation-provenance-complete"' not in render_interface_response(
        response
    )
    assert 'class="citation-provenance-incomplete"' not in render_interface_response(
        response
    )
    assert 'class="citation-provenance-unavailable"' not in render_interface_response(
        response
    )


__all__ = [name for name in globals() if name.startswith("test_")]
