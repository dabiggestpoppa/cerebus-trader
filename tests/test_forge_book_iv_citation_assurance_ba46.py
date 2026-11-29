"""BA-46: Final Citation Assurance & Scope Reconciliation.

Each driver proves one of the BA-46 required assurances:

1. EV-GATE-02 requirement reconciliation (documented in RATIFICATION_SUPPLEMENT.md §6).
2. Canonical reference versus alias authorization (a nested provenance digest is
   the citation's *own* identifier binding, never another source's digest).
3. Legacy authority downgrade protection (a sidecar-bearing answer never takes
   the legacy V2 path; a sidecar-absent answer makes no completeness claim).
4. Provenance completeness semantics (COMPLETE / INCOMPLETE / UNAVAILABLE edge
   cases pinned, never silently promoted).
5. Evaluation V4 reproducibility (the harness output matches the recorded JSON
   exactly, so no new evaluation version is needed or introduced).
6. Definitive citation gate exit verdict (documented; PARTIAL, BG-C BLOCKED).
7. Operational integration handoff (documented; the consumer contract).

No skips, no xfails, no assertion-free drivers, no fixture-driven runtime
authorization. IV.2 and IV.3 are not reopened. No new evaluation version is
introduced.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from app.forge.ask_cerebus.answer import validate_answer
from app.forge.ask_cerebus.answer.citation_authority import (
    CITATION_AUTHORITY_CONTRACT_V1,
    PROVENANCE_COMPLETE,
    PROVENANCE_INCOMPLETE,
    PROVENANCE_UNAVAILABLE,
    build_citation_authority,
    source_identity_digest,
)
from app.forge.ask_cerebus.answer.resolution import PackageIndex
from app.forge.ask_cerebus.answer.schema import CitationRef, ValidatedAnswer
from app.forge.book_v.presentation.adapter import PresentationAdapter
from app.forge.book_v.presentation.citation_policy import (
    answer_reference_surface,
    authorize_citation,
    provenance_digest,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import importlib.util

_spec = importlib.util.spec_from_file_location(
    "q5_scenarios_ba46",
    ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
)
assert _spec is not None and _spec.loader is not None
_q5 = importlib.util.module_from_spec(_spec)
sys.modules["q5_scenarios_ba46"] = _q5
_spec.loader.exec_module(_q5)

Q5_CASES = {scenario.id: scenario for scenario in _q5.cases()}
ADAPTER = PresentationAdapter()
EVIDENCE_DIR = ROOT / "implementation/forge/book_iv/citation_authority_amendment_1"


def _dto(case_id: str) -> ValidatedAnswer:
    case = Q5_CASES[case_id]
    return validate_answer(case.draft, case.package)


# ---------------------------------------------------------------------------
# 2. Canonical reference versus alias authorization
# ---------------------------------------------------------------------------


def test_ba46_canonical_vs_alias_digest_upstream() -> None:
    """A nested digest is the citation's own identifier binding (canonical);

    another source's digest is an alias and is withheld upstream.
    """
    index = PackageIndex.build(Q5_CASES["Q5-05"].package)
    own = source_identity_digest("CL.XAU.GAME.001")
    alias = source_identity_digest("TERM.REKEY")  # a *different* source's digest

    own_citation = CitationRef(
        source_ref_id="CL.XAU.GAME.001",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=(own,),
        generation="XAU.GAME",
    )
    own_record = build_citation_authority(
        index=index, prepared=(), citations=(own_citation,), answer_id="ANS.test"
    )[0]
    assert own_record.provenance_refs == (own,)
    assert own_record.withheld_count == 0
    assert own_record.provenance_status == PROVENANCE_COMPLETE

    alias_citation = CitationRef(
        source_ref_id="CL.XAU.GAME.001",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=(alias,),
        generation="XAU.GAME",
    )
    alias_record = build_citation_authority(
        index=index, prepared=(), citations=(alias_citation,), answer_id="ANS.test"
    )[0]
    assert alias_record.provenance_refs == ()
    assert alias_record.withheld_count == 1
    assert alias_record.provenance_status == PROVENANCE_INCOMPLETE


def test_ba46_book_v_alias_digest_refused() -> None:
    """Book V refuses a nested digest that belongs to another source (alias).

    Only the citation's own digest is authorized as a nested provenance
    element; declared identities remain authorized as nested elements.
    """
    surface = answer_reference_surface(_dto("Q5-05"))
    own = provenance_digest("CL.XAU.GAME.001")
    alias = provenance_digest("TERM.REKEY")

    assert surface.authorizes_nested(own, citation_source_ref_id="CL.XAU.GAME.001") is True
    assert surface.authorizes_nested(alias, citation_source_ref_id="CL.XAU.GAME.001") is False


# ---------------------------------------------------------------------------
# 3. Legacy authority downgrade protection
# ---------------------------------------------------------------------------


def test_ba46_sidecar_present_never_legacy() -> None:
    """An answer that carries the BA-45 sidecar uses the upstream path for

    every cited source; it never falls back to the legacy V2 derivation.
    """
    dto = _dto("Q5-05")
    assert dto.citation_authority, "Q5-05 must carry a sidecar for this test"
    surface = answer_reference_surface(dto)
    assert surface.citation_authority

    for citation in dto.citations:
        decision = authorize_citation(citation, surface)
        assert decision.authorized is True, citation.source_ref_id
        assert decision.reason == "authorized_for_response", (
            citation.source_ref_id,
            decision.reason,
        )
        # A completeness claim is present (upstream path), not the legacy
        # empty status.
        assert decision.provenance_status in (
            PROVENANCE_COMPLETE,
            PROVENANCE_INCOMPLETE,
            PROVENANCE_UNAVAILABLE,
        )


def test_ba47_current_authority_removed_fails_closed() -> None:
    """Negative control: removing current authority fails closed.

    A current answer (authority contract
    ``CITATION_AUTHORITY_CONTRACT_V1``) with its sidecar removed must not
    degrade to the legacy V2 derivation. This replaces the legacy positive
    control that ``test_ba46_sidecar_absent_legacy_no_completeness`` used
    (which took a freshly validated answer, stripped its authority, and
    expected legacy authorization to succeed -- that contradicts BA-46's
    downgrade protection, because a current answer with missing authority is
    not a legacy answer).

    Old expectation (defective): authorized, reason
    ``authorized_for_response_legacy``, no completeness claim.
    Corrected expectation: refused ``no_upstream_authority``, nothing
    projected, no completeness claim rendered.
    """
    dto = replace(_dto("Q5-05"), citation_authority=())
    assert dto.citation_authority_contract == CITATION_AUTHORITY_CONTRACT_V1
    surface = answer_reference_surface(dto)
    assert surface.authority_contract == CITATION_AUTHORITY_CONTRACT_V1
    assert surface.citation_authority == ()

    decision = authorize_citation(dto.citations[0], surface)
    assert decision.authorized is False
    assert decision.reason == "no_upstream_authority"
    assert decision.provenance_status == ""
    assert decision.supporting_evidence_refs == ()
    assert decision.nested_omitted is False

    # The citation is not projected at all: no completeness indicator can leak.
    response = ADAPTER.present(dto)
    assert dto.citations[0].source_ref_id not in {
        citation.source_ref_id for citation in response.citations
    }


def test_ba47_genuine_legacy_keeps_v2_derivation() -> None:
    """Positive control: explicit legacy ingestion keeps the BA-44 V2 path.

    A DTO that establishes no authority contract at all (genuine pre-BA-45
    legacy ingestion) still takes the legacy derivation and makes no
    completeness claim. Legacy authorization is selected only explicitly --
    never merely because current authority records disappeared.
    """
    dto = replace(
        _dto("Q5-05"),
        citation_authority=(),
        citation_authority_contract="",
    )
    assert dto.citation_authority_contract == ""
    surface = answer_reference_surface(dto)
    assert surface.citation_authority == ()

    decision = authorize_citation(dto.citations[0], surface)
    assert decision.authorized is True
    assert decision.reason == "authorized_for_response_legacy"
    assert decision.provenance_status == ""
    assert decision.supporting_evidence_refs == ()
    assert decision.nested_omitted is False

    # The rendered surface carries no provenance-status claim for a legacy DTO.
    response = ADAPTER.present(dto)
    for citation in response.citations:
        assert citation.provenance_status == "", citation.source_ref_id


def test_ba46_sidecar_citation_not_recorded_is_refused_not_downgraded() -> None:
    """A citation the sidecar has no record for is refused; it is never

    silently granted legacy authority just because the answer has a sidecar
    for other citations.
    """
    base = _dto("Q5-05")
    foreign = CitationRef(
        source_ref_id="CL.FOREIGN.RESPONSE.999",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        generation="XAU.GAME",
    )
    injected = replace(base, citations=base.citations + (foreign,))
    surface = answer_reference_surface(injected)
    assert surface.citation_authority  # sidecar present for other citations

    decision = authorize_citation(foreign, surface)
    assert decision.authorized is False
    assert decision.reason == "no_upstream_authority"
    # The foreign citation is not projected at all.
    projected = ADAPTER.present(injected)
    assert foreign.source_ref_id not in {
        c.source_ref_id for c in projected.citations
    }


# ---------------------------------------------------------------------------
# 4. Provenance completeness semantics
# ---------------------------------------------------------------------------


def test_ba46_provenance_completeness_zero_declared_is_unavailable() -> None:
    """A citation declaring no provenance or evidence is UNAVAILABLE, not

    COMPLETE. Completeness requires at least one verified declared element.
    """
    index = PackageIndex.build(Q5_CASES["Q5-05"].package)
    citation = CitationRef(
        source_ref_id="CL.XAU.GAME.001",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=(),
        evidence_refs=(),
        generation="XAU.GAME",
    )
    record = build_citation_authority(
        index=index, prepared=(), citations=(citation,), answer_id="ANS.test"
    )[0]
    assert record.provenance_status == PROVENANCE_UNAVAILABLE
    assert record.withheld_count == 0
    assert record.provenance_refs == ()
    assert record.evidence_refs == ()


def test_ba46_provenance_completeness_all_withheld_is_incomplete() -> None:
    """Every declared element withheld -> INCOMPLETE, counted, never silent."""

    citation = CitationRef(
        source_ref_id="CL.XAU.GAME.001",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=("PKG." + "0" * 32, "ROW.42"),
        generation="XAU.GAME",
    )
    record = build_citation_authority(
        index=PackageIndex.build(Q5_CASES["Q5-05"].package),
        prepared=(),
        citations=(citation,),
        answer_id="ANS.test",
    )[0]
    assert record.provenance_refs == ()
    assert record.evidence_refs == ()
    assert record.withheld_count == 2
    assert record.provenance_status == PROVENANCE_INCOMPLETE


def test_ba46_provenance_completeness_partial_withheld_is_incomplete() -> None:
    """Some declared elements withheld, some verified -> INCOMPLETE with the

    verified elements retained and the withheld count reported.
    """
    own = source_identity_digest("CL.XAU.GAME.001")
    citation = CitationRef(
        source_ref_id="CL.XAU.GAME.001",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=("PKG." + "0" * 32, own),
        generation="XAU.GAME",
    )
    record = build_citation_authority(
        index=PackageIndex.build(Q5_CASES["Q5-05"].package),
        prepared=(),
        citations=(citation,),
        answer_id="ANS.test",
    )[0]
    assert record.provenance_refs == (own,)
    assert record.withheld_count == 1
    assert record.provenance_status == PROVENANCE_INCOMPLETE


# ---------------------------------------------------------------------------
# 5. Evaluation V4 reproducibility
# ---------------------------------------------------------------------------


def test_ba46_evaluation_v4_reproducible() -> None:
    """The V4 harness reproduces the recorded measurement exactly from source.

    Running it independently must yield the same JSON; if it does not, the
    measurement is not reproducible and the recorded JSON is not evidence.
    No new evaluation version is introduced by this check.
    """
    result = subprocess.run(
        [sys.executable, str(EVIDENCE_DIR / "measure_evaluation_v4.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    produced = json.loads(result.stdout)
    recorded = json.loads(
        (EVIDENCE_DIR / "EVALUATION_V4_MEASUREMENT.json").read_text(encoding="utf-8")
    )
    assert produced == recorded, "V4 measurement is not reproducible from source"
    assert produced["cases_declared"] == 25
    assert produced["cases_observed"] == 24
    assert produced["digest_of_complete_ground_truth"].startswith("sha256:")


# ---------------------------------------------------------------------------
# 7. Operational integration handoff contract (consumer-facing assertions)
# ---------------------------------------------------------------------------


def test_ba46_consumer_payload_exposes_authority_fields() -> None:
    """The Book V consumer payload carries the authority fields operations

    integrate against: provenance_status and supporting_evidence_refs, with
    the raw authorization seal never serialized.
    """
    payload = ADAPTER.present(_dto("Q5-05")).payload()
    text = json.dumps(payload)
    assert "authorization" not in text
    assert "CITATION_AUTHORITY_CONTRACT" not in text
    citation = next(
        c for c in payload["citations"] if c["source_ref_id"] == "CL.XAU.GAME.001"
    )
    assert citation["provenance_status"] == PROVENANCE_COMPLETE
    assert citation["supporting_evidence_refs"] == ["EV.XAU.GAME.001"]
    assert citation["source_ref_type"] == "CLAIM"
    assert citation["source_status"] == "VALIDATED"
    assert citation["generation"] == "XAU.GAME"


def test_ba46_sidecar_contract_version_pinned() -> None:
    """The published sidecar carries the ratified contract version so

    consumers can reject unknown versions rather than coercing them.
    """
    for record in _dto("Q5-05").citation_authority:
        assert record.contract_version == CITATION_AUTHORITY_CONTRACT_V1


__all__ = [name for name in globals() if name.startswith("test_")]
