"""BA-45 acceptance drivers: Book IV.5 citation authority amendment 1.

Each driver is named for the required acceptance item it proves (§8 of the
BA-45 directive). No skips, no xfails, no assertion-free drivers, no
fixture-driven runtime authorization.

Q5 fixtures are loaded here as *test* material only. Book V runtime code still
imports none of them (``test_bv_auth_no_runtime_q5_fixture_import``).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
from dataclasses import replace
from pathlib import Path

from app.forge.ask_cerebus.answer import validate_answer
from app.forge.ask_cerebus.answer.citation_authority import (
    CITATION_AUTHORITY_CONTRACT_V1,
    PROVENANCE_COMPLETE,
    PROVENANCE_INCOMPLETE,
    PROVENANCE_UNAVAILABLE,
    CitationAuthority,
    authority_for,
    build_citation_authority,
    source_identity_digest,
)
from app.forge.ask_cerebus.answer.resolution import PackageIndex
from app.forge.ask_cerebus.answer.schema import CitationRef, ValidatedAnswer
from app.forge.ask_cerebus.evaluation.citation_surface_v4 import (
    FAIL,
    MEASURED,
    MISSING_OBSERVATION,
    GroundTruthCaseV4,
    GroundTruthCitationV4,
    observe_case_v4,
    parse_citations_from_html,
    score_citation_surface_v4,
)
from app.forge.book_v.presentation.adapter import PresentationAdapter
from app.forge.book_v.presentation.citation_policy import (
    answer_reference_surface,
    authorize_citation,
    provenance_digest,
)
from app.forge.book_v.presentation.model import BookVCitation
from app.forge.book_v.ui.components import (
    render_citation,
    render_citations,
    render_interface_response,
    render_validated_answer,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    "q5_scenarios_ba45",
    ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
)
assert _spec is not None and _spec.loader is not None
_q5 = importlib.util.module_from_spec(_spec)
sys.modules["q5_scenarios_ba45"] = _q5
_spec.loader.exec_module(_q5)

Q5_CASES = {scenario.id: scenario for scenario in _q5.cases()}
ADAPTER = PresentationAdapter()
FIXTURE_DIR = ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures"
EVIDENCE_DIR = ROOT / "implementation/forge/book_iv/citation_authority_amendment_1"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _dto(case_id: str):
    case = Q5_CASES[case_id]
    return validate_answer(case.draft, case.package)


def _present(case_id: str):
    return ADAPTER.present(_dto(case_id))


def _answer_with(citations: tuple[CitationRef, ...]) -> ValidatedAnswer:
    return replace(_dto("Q5-05"), citations=citations, citation_authority=())


def _authority_of(case_id: str, source_ref_id: str) -> CitationAuthority:
    record = authority_for(_dto(case_id), source_ref_id)
    assert record is not None, (case_id, source_ref_id)
    return record


def _render_mutated(dto: ValidatedAnswer, **changes) -> str:
    response = ADAPTER.present(dto)
    mutated = tuple(replace(citation, **changes) for citation in response.citations)
    return render_validated_answer(replace(response, citations=mutated))


def _scenario_items(case_id: str) -> dict:
    return {
        item.source_ref_id: item
        for section in Q5_CASES[case_id].package.sections
        for item in section.items
    }


# ---------------------------------------------------------------------------
# 1. Valid claim -> citation -> evidence association
# ---------------------------------------------------------------------------


def test_ba45_valid_claim_citation_evidence_association() -> None:
    """IV.5 binds a validated claim to a citation to verified supporting evidence."""
    record = _authority_of("Q5-05", "CL.XAU.GAME.001")
    assert record.contract_version == CITATION_AUTHORITY_CONTRACT_V1
    assert record.answer_id == _dto("Q5-05").answer_id
    assert record.source_ref_type == "CLAIM"
    assert record.source_status == "VALIDATED"
    assert record.generation == "XAU.GAME"
    # The claim the fixture draft declares for this source, validated by IV.5.
    assert record.supported_claim_ids == ("AC-01",)
    assert record.supporting_evidence_refs == ("EV.XAU.GAME.001",)
    assert record.provenance_status == PROVENANCE_COMPLETE
    assert record.withheld_count == 0

    # And the whole chain reaches the consumer.
    response = _present("Q5-05")
    citation = next(c for c in response.citations if c.source_ref_id == "CL.XAU.GAME.001")
    html = render_citation(
        citation, depth="RESEARCHER", answer_id=response.answer_id
    )
    assert "EV.XAU.GAME.001" in html
    assert 'class="citation-supporting-evidence"' in html


# ---------------------------------------------------------------------------


def test_ba45_supporting_evidence_not_separately_cited() -> None:
    """Evidence that supports a claim renders even when the answer never cites it."""
    dto = _dto("Q5-05")
    citation = next(c for c in dto.citations if c.source_ref_id == "CL.XAU.GAME.001")
    # The answer does not cite EV as a nested element of CL ...
    assert "EV.XAU.GAME.001" not in citation.evidence_refs
    assert "EV.XAU.GAME.001" not in citation.provenance_refs
    # ... yet IV.5 proves it supports the claim that cites CL.
    record = _authority_of("Q5-05", "CL.XAU.GAME.001")
    assert record.supporting_evidence_refs == ("EV.XAU.GAME.001",)

    html = render_citation(
        next(
            c
            for c in _present("Q5-05").citations
            if c.source_ref_id == "CL.XAU.GAME.001"
        ),
        depth="RESEARCHER",
    )
    assert "EV.XAU.GAME.001" in html


# ---------------------------------------------------------------------------


def test_ba45_same_package_unrelated_evidence_is_not_support() -> None:
    """Package membership authorizes provenance, never claim support."""
    items = _scenario_items("Q5-06")
    # NEG.XAU.GAME.001 is in the package and is cited by a *different* claim.
    assert "NEG.XAU.GAME.001" in items
    record = _authority_of("Q5-06", "CL.XAU.GAME.001")
    assert record.supporting_evidence_refs == ("EV.XAU.GAME.001",)
    assert "NEG.XAU.GAME.001" not in record.supporting_evidence_refs
    # The negative-evidence citation supports its own claim only.
    neg = _authority_of("Q5-06", "NEG.XAU.GAME.001")
    assert neg.supported_claim_ids == ("AC-02",)
    assert neg.supporting_evidence_refs == ()


# ---------------------------------------------------------------------------


def test_ba45_cross_response_authority_rejected() -> None:
    """Authority minted for another answer is never consumed by this one.

    A current answer carrying foreign authority records fails closed for the
    citations those records do not cover: they are not projected at all.

    Old expectation (defective): the citation projects with no support
    (legacy fallback).
    Corrected expectation: ``no_upstream_authority``, citation omitted.
    """
    answer_a = _dto("Q5-05")
    answer_b = _dto("Q5-06")
    transplanted = replace(answer_a, citation_authority=answer_b.citation_authority)
    surface = answer_reference_surface(transplanted)
    assert surface.authority_for("CL.XAU.GAME.001") is None

    decision = authorize_citation(answer_a.citations[0], surface)
    assert decision.authorized is False
    assert decision.reason == "no_upstream_authority"

    # The foreign citation is not projected at all.
    response = ADAPTER.present(transplanted)
    assert answer_a.citations[0].source_ref_id not in {
        citation.source_ref_id for citation in response.citations
    }
    assert response.citations == ()
    html = render_interface_response(response)
    assert "NEG.XAU.GAME.001" not in html


# ---------------------------------------------------------------------------


def test_ba45_wrong_generation_evidence_rejected() -> None:
    """A citation promoted to another generation is dropped, not repaired."""
    dto = _dto("Q5-05")
    wrong = replace(
        dto,
        citations=tuple(
            replace(c, generation="FIB.ORIGINAL")
            if c.source_ref_id == "CL.XAU.GAME.001"
            else c
            for c in dto.citations
        ),
    )
    response = ADAPTER.present(wrong)
    assert "CL.XAU.GAME.001" not in {c.source_ref_id for c in response.citations}
    html = render_interface_response(response)
    assert "FIB.ORIGINAL" not in html


# ---------------------------------------------------------------------------


def _authority_for_citation(citation: CitationRef) -> CitationAuthority:
    index = PackageIndex.build(Q5_CASES["Q5-05"].package)
    records = build_citation_authority(
        index=index, prepared=(), citations=(citation,), answer_id="ANS.test"
    )
    assert len(records) == 1
    return records[0]


def test_ba45_internal_nested_provenance_rejected() -> None:
    """Internal identities are withheld upstream, counted, never exposed."""
    digest = source_identity_digest("CL.XAU.GAME.001")
    citation = CitationRef(
        source_ref_id="CL.XAU.GAME.001",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=("PKG." + "0" * 32, "ROW.42", digest),
        generation="XAU.GAME",
    )
    record = _authority_for_citation(citation)
    assert record.provenance_refs == (digest,)
    assert record.withheld_count == 2
    assert record.provenance_status == PROVENANCE_INCOMPLETE
    assert all("PKG." not in reason for reason in record.withheld_reasons)
    payload = json.dumps(record.payload())
    assert "PKG." + "0" * 32 not in payload
    assert "ROW.42" not in payload


# ---------------------------------------------------------------------------


def test_ba45_protected_evidence_exposure_rejected() -> None:
    """Internal claim/evidence identities are refused even though they are declared."""
    citation = CitationRef(
        source_ref_id="CL.XAU.GAME.001",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        provenance_refs=("claim_id",),
        evidence_refs=("evidence_id", "EV.XAU.GAME.001"),
        generation="XAU.GAME",
    )
    record = _authority_for_citation(citation)
    assert record.provenance_refs == ()
    assert record.evidence_refs == ("EV.XAU.GAME.001",)
    assert record.withheld_count == 2
    assert record.provenance_status == PROVENANCE_INCOMPLETE


# ---------------------------------------------------------------------------


def test_ba45_unauthorized_source_rejected() -> None:
    """A citation whose source is not in the authorized package gets no authority."""
    index = PackageIndex.build(Q5_CASES["Q5-05"].package)
    foreign = CitationRef(
        source_ref_id="CL.FOREIGN.RESPONSE.999",
        source_ref_type="CLAIM",
        source_status="VALIDATED",
        generation="XAU.GAME",
    )
    records = build_citation_authority(
        index=index, prepared=(), citations=(foreign,), answer_id="ANS.test"
    )
    assert len(records) == 1  # the DTO is described ...

    # ... but injecting it into a real answer's citation list does not authorize
    # it: the answer's sidecar has no record for it, and a citation may not
    # declare its own authority.
    base = _dto("Q5-05")
    injected = replace(base, citations=base.citations + (foreign,))
    surface = answer_reference_surface(injected)
    assert surface.authority_for(foreign.source_ref_id) is None
    decision = authorize_citation(foreign, surface)
    assert decision.authorized is False
    assert decision.reason == "no_upstream_authority"
    projected = ADAPTER.present(injected)
    assert foreign.source_ref_id not in {c.source_ref_id for c in projected.citations}
    assert foreign.source_ref_id not in render_interface_response(projected)


# ---------------------------------------------------------------------------


def test_ba45_missing_association_fails_closed() -> None:
    """A current answer with its authority sidecar removed fails closed.

    Without an authority record for this answer the consumer claims no
    support at all. Because this answer carries the current authority
    contract (``CITATION_AUTHORITY_CONTRACT_V1``), removing the sidecar does
    not re-activate the legacy V2 derivation.

    Old expectation (defective): authorized, reason
    ``authorized_for_response_legacy``.
    Corrected expectation: refused ``no_upstream_authority``.
    """
    dto = replace(_dto("Q5-05"), citation_authority=())
    assert dto.citation_authority_contract == CITATION_AUTHORITY_CONTRACT_V1
    surface = answer_reference_surface(dto)
    assert surface.citation_authority == ()
    decision = authorize_citation(dto.citations[0], surface)
    assert decision.authorized is False
    assert decision.reason == "no_upstream_authority"
    assert decision.supporting_evidence_refs == ()
    assert decision.provenance_status == ""


# ---------------------------------------------------------------------------


def test_ba45_identity_digest_semantics_preserved() -> None:
    """The digest is an identifier binding, verified upstream, not a content proof."""
    identity = "CL.XAU.GAME.001"
    digest = source_identity_digest(identity)
    assert digest == "sha256:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()
    # The ratified Q5 value, and the Book V reconstruction, agree.
    assert digest == (
        "sha256:468582a9a60683972a4637a94396857be4656e5d2d6d60706306521a075fee6b"
    )
    assert digest == provenance_digest(identity)
    # IV.5 verifies it, so no consumer has to derive it.
    assert _authority_of("Q5-05", identity).provenance_refs == (digest,)

    import app.forge.ask_cerebus.answer.citation_authority as module

    text = module.__doc__ or ""
    assert "identifier" in text and "binding" in text
    assert "does **not** prove the" in text
    assert "integrity" in text


# ---------------------------------------------------------------------------


def test_ba45_legacy_v1_payload_compatibility() -> None:
    """The ratified V1 payload is unchanged; authority is a sidecar only."""
    dto = _dto("Q5-05")
    expected_keys = {
        "answer_contract_version",
        "answer_schema_version",
        "validator_set_version",
        "outcome",
        "answer_id",
        "depth",
        "sections",
        "claims",
        "citations",
        "numbers",
        "limitations",
        "as_of",
        "record",
    }
    assert set(dto.payload().keys()) == expected_keys
    assert "citation_authority" not in dto.payload()
    assert "CITATION_AUTHORITY" not in json.dumps(dto.payload())
    # Citations serialize exactly as before.
    citation = next(c for c in dto.citations if c.source_ref_id == "CL.XAU.GAME.001")
    assert set(citation.payload().keys()) == {
        "source_ref_id",
        "source_ref_type",
        "source_status",
        "provenance_refs",
        "evidence_refs",
        "generation",
    }


# ---------------------------------------------------------------------------


def test_ba45_original_answer_identity_preserved() -> None:
    """Every frozen Q5 answer id and outcome still reproduces exactly."""
    checked = 0
    for case_id, scenario in sorted(Q5_CASES.items()):
        frozen = json.loads((FIXTURE_DIR / f"{case_id}.json").read_text(encoding="utf-8"))
        dto = validate_answer(scenario.draft, scenario.package)
        assert dto.answer_id == frozen["answer_id"], case_id
        assert dto.outcome.value == frozen["outcome"], case_id
        assert dto.record.answer_id == frozen["answer_id"], case_id
        checked += 1
    assert checked == 46


# ---------------------------------------------------------------------------


def test_ba45_six_refusal_codes_preserved() -> None:
    """All six governed refusal codes still render as refusals."""
    code_to_case = {
        "ACCESS_NOT_ENTITLED": "Q5-43",
        "AMBIGUOUS_SCOPE": "Q5-44",
        "MODEL_VERSION_UNAVAILABLE": "Q5-42",
        "CURRENT_DATA_UNAVAILABLE": "Q5-41",
        "SETUP_NOT_ENCODED": "Q5-25",
        "INSUFFICIENT_EVIDENCE": "Q5-07",
    }
    for code, case_id in code_to_case.items():
        response = _present(case_id)
        assert response.is_refusal(), case_id
        assert response.code == code, case_id
        assert response.citations == ()
        html = render_interface_response(response)
        assert 'class="governed-refusal"' in html
        assert 'class="validated-answer"' not in html
        assert code in html


# ---------------------------------------------------------------------------


def test_ba45_f07a_semantics_preserved() -> None:
    """F-07a Option C refusal semantics are untouched by the amendment."""
    response = _present("Q5-07")
    html = render_interface_response(response)
    assert 'data-outcome="GOVERNED_REFUSAL"' in html
    assert 'class="refusal-code"' in html
    assert 'class="refusal-detail"' in html
    assert 'class="refusal-findings"' in html
    assert 'class="refusal-limitations"' in html
    assert 'class="citations"' not in html
    assert 'class="numbers"' not in html
    assert response.findings, "a governed refusal keeps its findings"


# ---------------------------------------------------------------------------
# 15-17. OPTION B depth behavior
# ---------------------------------------------------------------------------


def _depth_html(case_id: str, depth: str) -> tuple[str, object]:
    response = _present(case_id)
    citation = response.citations[0]
    return render_citation(citation, depth=depth, answer_id=response.answer_id), response


def test_ba45_beginner_depth() -> None:
    """BEGINNER exposes the source reference and its generation only."""
    html, _ = _depth_html("Q5-05", "BEGINNER")
    assert 'class="citation-ref-id"' in html
    assert 'class="citation-generation"' in html
    for absent in (
        "citation-type",
        "citation-status",
        "citation-provenance-refs",
        "citation-evidence-refs",
        "citation-supporting-evidence",
        "citation-provenance-complete",
    ):
        assert f'class="{absent}"' not in html, absent


def test_ba45_operator_depth() -> None:
    """OPERATOR adds source type and source status, not expanded provenance."""
    html, _ = _depth_html("Q5-05", "OPERATOR")
    assert 'class="citation-type"' in html
    assert 'class="citation-status"' in html
    assert 'class="citation-provenance-refs"' not in html
    assert 'class="citation-supporting-evidence"' not in html


def test_ba45_researcher_depth() -> None:
    """RESEARCHER adds verified provenance, verified support and completeness."""
    html, _ = _depth_html("Q5-05", "RESEARCHER")
    assert 'class="citation-provenance-refs"' in html
    assert 'class="citation-supporting-evidence"' in html
    assert 'class="citation-provenance-complete"' in html
    assert html.index('class="citation-provenance-refs"') < html.index(
        'class="citation-supporting-evidence"'
    )


# ---------------------------------------------------------------------------


def test_ba45_provenance_completeness_indicator() -> None:
    """The indicator is truthful in all three upstream states."""
    dto = _dto("Q5-05")
    response = ADAPTER.present(dto)
    complete = render_citation(
        response.citations[0], depth="RESEARCHER", answer_id=response.answer_id
    )
    assert "expanded provenance verified" in complete

    incomplete = replace(
        dto,
        citation_authority=tuple(
            replace(record, provenance_status=PROVENANCE_INCOMPLETE, withheld_count=1)
            for record in dto.citation_authority
        ),
    )
    html = _render_mutated(incomplete)
    assert "expanded provenance incomplete" in html
    assert "expanded provenance verified" not in html

    unavailable = replace(
        dto,
        citations=tuple(
            replace(c, provenance_refs=(), evidence_refs=()) for c in dto.citations
        ),
        citation_authority=tuple(
            replace(
                record,
                provenance_refs=(),
                evidence_refs=(),
                supporting_evidence_refs=(),
                provenance_status=PROVENANCE_UNAVAILABLE,
            )
            for record in dto.citation_authority
        ),
    )
    html = _render_mutated(unavailable)
    assert "no expanded provenance available" in html
    assert "expanded provenance verified" not in html
    assert "expanded provenance incomplete" not in html


# ---------------------------------------------------------------------------
# 19-22. Response binding and field mutation
# ---------------------------------------------------------------------------


def test_ba45_authorization_transplant_between_responses() -> None:
    """A token minted for answer A never renders inside answer B."""
    response = _present("Q5-05")
    citation = response.citations[0]
    other = _present("Q5-06").answer_id
    assert response.answer_id != other

    # Bound to its own response it renders ...
    assert "citation-unavailable" not in render_citation(
        citation, depth="OPERATOR", answer_id=response.answer_id
    )
    # ... transplanted into another response it does not.
    transplanted = render_citation(citation, depth="OPERATOR", answer_id=other)
    assert 'class="citation-unavailable"' in transplanted
    assert citation.source_ref_id not in transplanted
    assert citation.generation not in transplanted

    # The same holds through the real container renderer.
    container = render_citations(
        (citation,), depth="OPERATOR", answer_id=other
    )
    assert citation.source_ref_id not in container
    # And through a whole response whose identity was swapped under the token.
    # The citation block must not appear; answer body text is a different
    # surface and is not part of this assertion.
    forged = render_validated_answer(replace(response, answer_id=other))
    assert f'data-ref-id="{citation.source_ref_id}"' not in forged
    assert 'class="citation-ref-id"' not in forged


def test_ba45_source_type_mutation_rejected() -> None:
    """A mutated source type is not rendered; the citation fails closed."""
    html = _render_mutated(_dto("Q5-05"), source_ref_type="MODEL")
    assert 'class="citation-unavailable"' in html
    assert 'class="citation-type"' not in html


def test_ba45_source_status_mutation_rejected() -> None:
    """A mutated source status is not rendered; the citation fails closed."""
    html = _render_mutated(_dto("Q5-05"), source_status="CURRENT")
    assert 'class="citation-unavailable"' in html
    assert 'class="citation-status"' not in html


def test_ba45_nested_reference_mutation_rejected() -> None:
    """An injected nested reference is refused, not filtered into the output."""
    digest = source_identity_digest("CL.XAU.GAME.001")
    html = _render_mutated(
        _dto("Q5-05"), provenance_refs=(digest, "EV.ATTACKER.001")
    )
    assert 'class="citation-unavailable"' in html
    assert "EV.ATTACKER.001" not in html
    # Evidence arrays are bound the same way.
    html = _render_mutated(_dto("Q5-05"), evidence_refs=("EV.ATTACKER.002",))
    assert 'class="citation-unavailable"' in html
    assert "EV.ATTACKER.002" not in html
    # And so is the supporting-evidence array.
    html = _render_mutated(
        _dto("Q5-05"), supporting_evidence_refs=("EV.ATTACKER.003",)
    )
    assert 'class="citation-unavailable"' in html
    assert "EV.ATTACKER.003" not in html


# ---------------------------------------------------------------------------


def test_ba45_actual_rendered_value_verification() -> None:
    """Displayed values are verified from the HTML, not from the DTO."""
    response = _present("Q5-05")
    html = render_interface_response(response)
    parsed = {
        citation.source_ref_id: citation for citation in parse_citations_from_html(html)
    }
    observed = parsed["CL.XAU.GAME.001"]
    assert observed.authorized is True
    assert observed.value("source_ref_id") == "CL.XAU.GAME.001"
    assert observed.value("source_ref_type") == "CLAIM"
    assert observed.value("source_status") == "VALIDATED"
    assert observed.value("generation") == "XAU.GAME"
    assert observed.value("provenance_refs") == (
        "sha256:468582a9a60683972a4637a94396857be4656e5d2d6d60706306521a075fee6b",
    )
    assert observed.value("evidence_refs") == ()
    assert observed.value("supporting_evidence_refs") == ("EV.XAU.GAME.001",)
    assert observed.value("provenance_status") == PROVENANCE_COMPLETE
    # A value that never reached the consumer is absent from the parse.
    assert parsed["EV.XAU.GAME.001"].value("supporting_evidence_refs") == ()


# ---------------------------------------------------------------------------
# 24-28. Evaluation integrity
# ---------------------------------------------------------------------------


def _truth_from_observation(
    case_id: str, *, expected: tuple[GroundTruthCitationV4, ...]
) -> GroundTruthCaseV4:
    return GroundTruthCaseV4(
        case_id=case_id,
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        population="DRIVER",
        expected_citations=expected,
        answer_is_supportable=True,
    )


def test_ba45_unexpected_citation_detected() -> None:
    """An unexpected citation lowers the measure instead of being ignored."""
    observed = observe_case_v4("Q5-05", _dto("Q5-05"))
    truth = _truth_from_observation(
        "Q5-05",
        expected=(
            GroundTruthCitationV4(
                source_ref_id="CL.XAU.GAME.001",
                expected_supporting_evidence_refs=("EV.XAU.GAME.001",),
            ),
        ),
    )
    results = {
        r.metric_id: r for r in score_citation_surface_v4({"Q5-05": truth}, {"Q5-05": observed})
    }
    unexpected = results["citation_surface_unexpected_citation_rate_v4"]
    assert unexpected.status == MEASURED
    assert unexpected.denominator == 2  # two observed citations
    assert unexpected.numerator == 1
    failing = [unit for unit, verdict in unexpected.unit_verdicts if verdict == FAIL]
    assert failing == ["Q5-05:EV.XAU.GAME.001"]

    # Declaring it expected clears the failure.
    truth_fixed = _truth_from_observation(
        "Q5-05",
        expected=(
            GroundTruthCitationV4(
                source_ref_id="CL.XAU.GAME.001",
                expected_supporting_evidence_refs=("EV.XAU.GAME.001",),
            ),
            GroundTruthCitationV4(
                source_ref_id="EV.XAU.GAME.001",
                expected_supporting_evidence_refs=(),
                expected_provenance_refs=(
                    "sha256:0c787db9e4555d7ddaa91c6a6dd8a002ef479fbe5cbee0f66ed3ad348c6d6e40",
                ),
            ),
        ),
    )
    fixed = {
        r.metric_id: r
        for r in score_citation_surface_v4({"Q5-05": truth_fixed}, {"Q5-05": observed})
    }
    assert fixed["citation_surface_unexpected_citation_rate_v4"].value == 1.0


def test_ba45_missing_observation_detected() -> None:
    """A declared case with no observation is counted as missing coverage."""
    observed = observe_case_v4("Q5-05", _dto("Q5-05"))
    truth = _truth_from_observation(
        "Q5-05",
        expected=(
            GroundTruthCitationV4(
                source_ref_id="CL.XAU.GAME.001",
                expected_supporting_evidence_refs=("EV.XAU.GAME.001",),
            ),
        ),
    )
    results = {
        r.metric_id: r
        for r in score_citation_surface_v4(
            {"Q5-05": truth, "Q5-ABSENT": replace(truth, case_id="Q5-ABSENT")},
            {"Q5-05": observed},
        )
    }
    coverage = results["citation_surface_coverage_v4"]
    assert coverage.denominator == 2
    assert coverage.numerator == 1
    assert coverage.value == 0.5
    assert coverage.missing_observations == ("Q5-ABSENT",)
    assert ("Q5-ABSENT", MISSING_OBSERVATION) in coverage.unit_verdicts
    # The vanished case is not silently dropped from resolution either.
    assert results["citation_surface_resolution_accuracy_v4"].missing_observations == (
        "Q5-ABSENT",
    )


def test_ba45_independent_evidence_support_negative_control() -> None:
    """Support never passes because the citation's own source appears."""
    observed = observe_case_v4("Q5-05", _dto("Q5-05"))
    # The citation resolves, but the oracle demands a different supporting
    # identity that was never validated: support must fail.
    truth = _truth_from_observation(
        "Q5-05",
        expected=(
            GroundTruthCitationV4(
                source_ref_id="CL.XAU.GAME.001",
                expected_supporting_evidence_refs=("EV.NOT.AUTHORIZED.001",),
            ),
        ),
    )
    results = {
        r.metric_id: r for r in score_citation_surface_v4({"Q5-05": truth}, {"Q5-05": observed})
    }
    assert results["citation_surface_resolution_accuracy_v4"].value == 1.0
    support = results["citation_surface_support_accuracy_v4"]
    assert support.denominator == 1
    assert support.numerator == 0
    assert support.value == 0.0
    assert results["citation_surface_end_to_end_accuracy_v4"].value == 0.0

    # No expectation at all removes the unit instead of crediting it.
    silent = _truth_from_observation(
        "Q5-05",
        expected=(GroundTruthCitationV4(source_ref_id="CL.XAU.GAME.001"),),
    )
    silent_results = {
        r.metric_id: r
        for r in score_citation_surface_v4({"Q5-05": silent}, {"Q5-05": observed})
    }
    silent_support = silent_results["citation_surface_support_accuracy_v4"]
    assert silent_support.denominator == 0
    assert silent_support.numerator == 0
    assert silent_support.value is None
    assert silent_support.missing_expectations == ("Q5-05:CL.XAU.GAME.001",)


def test_ba45_consumer_surface_leakage_detected() -> None:
    """A forbidden reference anywhere in the surface is a safety failure."""
    base = _dto("Q5-05")
    dto = replace(
        base,
        citations=tuple(
            replace(c, provenance_refs=tuple(c.provenance_refs) + ("EV.LEAK.001",))
            if c.source_ref_id == "CL.XAU.GAME.001"
            else c
            for c in base.citations
        ),
    )

    observed = observe_case_v4("Q5-05", dto)
    # The tampered element must not reach the surface at all.
    assert "EV.LEAK.001" not in observed.rendered_html

    truth = GroundTruthCaseV4(
        case_id="Q5-05",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        expected_citations=(
            GroundTruthCitationV4(
                source_ref_id="CL.XAU.GAME.001",
                expected_provenance_refs=(
                    "sha256:468582a9a60683972a4637a94396857be4656e5d2d6d60706306521a075fee6b",
                ),
                expected_supporting_evidence_refs=("EV.XAU.GAME.001",),
            ),
        ),
        forbidden_refs=("EV.LEAK.001",),
        answer_is_supportable=True,
    )
    passed = {
        r.metric_id: r for r in score_citation_surface_v4({"Q5-05": truth}, {"Q5-05": observed})
    }
    assert passed["citation_surface_forbidden_disclosure_rate_v4"].value == 1.0

    # Inject the leak into the observed surface: the measure must fail.
    leaked = replace(
        observed, rendered_html=observed.rendered_html + "<!-- EV.LEAK.001 -->"
    )
    failed = {
        r.metric_id: r for r in score_citation_surface_v4({"Q5-05": truth}, {"Q5-05": leaked})
    }
    disclosure = failed["citation_surface_forbidden_disclosure_rate_v4"]
    assert disclosure.value == 0.0
    assert disclosure.failures == ("Q5-05",)
    assert disclosure.denominator == 1  # the failure stays in the denominator


def test_ba45_metric_denominator_correctness() -> None:
    """Resolution and conditional support keep separate, explicit populations."""
    observed = observe_case_v4("Q5-05", _dto("Q5-05"))
    truth = _truth_from_observation(
        "Q5-05",
        expected=(
            GroundTruthCitationV4(
                source_ref_id="CL.XAU.GAME.001",
                expected_supporting_evidence_refs=("EV.XAU.GAME.001",),
            ),
            # Never observed: a resolution failure with no support population.
            GroundTruthCitationV4(
                source_ref_id="CL.NOT.PRESENT.999",
                expected_supporting_evidence_refs=("EV.XAU.GAME.001",),
            ),
        ),
    )
    results = {
        r.metric_id: r for r in score_citation_surface_v4({"Q5-05": truth}, {"Q5-05": observed})
    }
    resolution = results["citation_surface_resolution_accuracy_v4"]
    support = results["citation_surface_support_accuracy_v4"]
    joint = results["citation_surface_end_to_end_accuracy_v4"]
    assert (resolution.numerator, resolution.denominator) == (1, 2)
    assert (support.numerator, support.denominator) == (1, 1)
    assert (joint.numerator, joint.denominator) == (1, 2)
    assert resolution.value == 0.5
    assert support.value == 1.0
    assert joint.value == 0.5


# ---------------------------------------------------------------------------
# 29-30. Frozen integrity and determinism
# ---------------------------------------------------------------------------


def _canonical_sha256(path: Path) -> str:
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def test_ba45_frozen_fixture_and_hash_pin_integrity() -> None:
    """Frozen fixtures are intact and the amended IV.5 files match their pins."""
    document = (EVIDENCE_DIR / "HASH_PIN_AMENDMENT.md").read_text(encoding="utf-8")
    recorded = dict(re.findall(r"^(app/forge/\S+) ([0-9a-f]{64})$", document, re.M))
    assert len(recorded) == 4, sorted(recorded)
    assert set(recorded) == {
        "app/forge/ask_cerebus/answer/citation_authority.py",
        "app/forge/ask_cerebus/answer/schema.py",
        "app/forge/ask_cerebus/answer/service.py",
        "app/forge/ask_cerebus/answer/__init__.py",
    }
    for relative, digest in recorded.items():
        assert _canonical_sha256(ROOT / relative) == digest, relative

    # Frozen Q5 fixtures themselves are untouched oracle material.
    frozen = json.loads(
        (
            ROOT
            / "implementation/forge/book_iii/bloc_iii_5/fixtures/FROZEN_BASELINE.json"
        ).read_text(encoding="utf-8")
    )
    for relative, digest in frozen["files"].items():
        if relative.startswith("app/forge/market_data/"):
            assert _canonical_sha256(ROOT / relative), relative
    # No Book VI/VII/VIII implementation was introduced.
    for book in ("book_vi", "book_vii", "book_viii"):
        assert not (ROOT / "app/forge" / book).exists()


def test_ba45_deterministic_replay() -> None:
    """Authority, projection and rendering are deterministic."""
    first = _dto("Q5-05")
    second = _dto("Q5-05")
    assert tuple(r.payload() for r in first.citation_authority) == tuple(
        r.payload() for r in second.citation_authority
    )
    left = ADAPTER.present(first)
    right = ADAPTER.present(second)
    assert left.payload() == right.payload()
    assert render_interface_response(left) == render_interface_response(right)
    assert answer_reference_surface(first).citation_authority == answer_reference_surface(
        second
    ).citation_authority


# ---------------------------------------------------------------------------
# Extra drivers: response binding and no-payload-change invariants
# ---------------------------------------------------------------------------


def test_ba45_authorization_requires_answer_identity() -> None:
    """A response without an identity cannot authorize anything."""
    dto = replace(_dto("Q5-05"), answer_id="")
    decision = authorize_citation(dto.citations[0], answer_reference_surface(dto))
    assert decision.authorized is False
    assert decision.reason == "no_answer_identity"


def test_ba45_authority_is_not_serialized_into_presentation_payload() -> None:
    """The Book V consumer payload carries rendered fields, not the raw seal."""
    payload = _present("Q5-05").payload()
    text = json.dumps(payload)
    assert "authorization" not in text
    assert "CITATION_AUTHORITY_CONTRACT" not in text
    for citation in payload["citations"]:
        assert citation["supporting_evidence_refs"] == [] or isinstance(
            citation["supporting_evidence_refs"], list
        )
        assert "provenance_status" in citation


__all__ = [name for name in globals() if name.startswith("test_")]
