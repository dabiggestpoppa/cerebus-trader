"""Reproducible BA-45 Evaluation V4 measurement.

Ground truth is authored from frozen Book IV Q5 fixture material (the ratified
oracle: package item type/status/generation, the item's own provenance/evidence
identities, and the *draft's* declared claim sources) plus explicit declarations
for the negative and authority-specific populations. It is never read from the
adapter, the renderer or a previous score.

Observation is the HTML the Book V presentation adapter and UI renderer actually
emitted; V4 parses every displayed value out of that HTML.

Two layers are under test, and each population names its own:

* ``VALID_ANSWER`` / ``GOVERNED_REFUSAL`` — the whole IV.5 → Book V path; the
  DTO is produced by ``validate_answer``.
* the ``AUTH-*`` populations — the Book V consumption boundary, whose input
  contract is a ``ValidatedAnswer`` DTO. They construct DTOs that a defective or
  hostile upstream could produce and declare what the corrected consumer must
  expose.

Run from the repository root::

    python implementation/forge/book_iv/citation_authority_amendment_1/measure_evaluation_v4.py
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.forge.ask_cerebus.answer import validate_answer  # noqa: E402
from app.forge.ask_cerebus.answer.citation_authority import (  # noqa: E402
    PROVENANCE_COMPLETE,
    PROVENANCE_INCOMPLETE,
    PROVENANCE_UNAVAILABLE,
)
from app.forge.ask_cerebus.answer.schema import ValidatedAnswer  # noqa: E402
from app.forge.ask_cerebus.evaluation.citation_surface_v4 import (  # noqa: E402
    GroundTruthCaseV4,
    GroundTruthCitationV4,
    observe_case_v4,
    score_citation_surface_v4,
)

ANSWER_CASES = (
    "Q5-01",
    "Q5-02",
    "Q5-03",
    "Q5-04",
    "Q5-05",
    "Q5-06",
    "Q5-26",
    "Q5-36",
    "Q5-45",
    "Q5-46",
)
REFUSAL_CASES = ("Q5-07", "Q5-25", "Q5-41", "Q5-42", "Q5-43", "Q5-44")


def _load_fixtures():
    spec = importlib.util.spec_from_file_location(
        "q5_scenarios_v4_measure",
        ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["q5_scenarios_v4_measure"] = module
    spec.loader.exec_module(module)
    return module


def _items(package) -> dict:
    return {
        item.source_ref_id: item
        for section in package.sections
        for item in section.items
    }


def _expected_support(scenario, citation_ref: str, items: dict) -> tuple[str, ...]:
    """Evidence the fixture draft itself says supports a claim citing this source.

    Independent of system output: this reads the frozen input contract, not the
    answer, the adapter or the renderer. A public citation's own identity is
    never returned as its own support.
    """

    support: list[str] = []
    for claim in scenario.draft.claims:
        if citation_ref not in claim.source_refs:
            continue
        for ref in claim.source_refs:
            item = items.get(ref)
            if (
                item is not None
                and item.source_ref_type.upper() == "EVIDENCE"
                and ref != citation_ref
                and ref not in support
            ):
                support.append(ref)
    return tuple(support)


def _expected_citations(scenario) -> tuple[GroundTruthCitationV4, ...]:
    items = _items(scenario.package)
    out: list[GroundTruthCitationV4] = []
    for ref in scenario.draft.citations:
        item = items.get(ref)
        if item is None:
            continue
        nested = tuple(item.provenance_refs) + tuple(item.evidence_refs)
        out.append(
            GroundTruthCitationV4(
                source_ref_id=item.source_ref_id,
                expected_generation=item.generation,
                expected_source_ref_type=item.source_ref_type,
                expected_source_status=item.source_status,
                expected_provenance_refs=tuple(item.provenance_refs),
                expected_evidence_refs=tuple(item.evidence_refs),
                expected_supporting_evidence_refs=_expected_support(scenario, ref, items),
                expected_provenance_status=(
                    PROVENANCE_COMPLETE if nested else PROVENANCE_UNAVAILABLE
                ),
            )
        )
    return tuple(out)


def _authority_truth(
    answer: ValidatedAnswer,
    *,
    supporting: tuple[str, ...],
    status: str,
    withheld_evidence: tuple[str, ...] = (),
) -> tuple[GroundTruthCitationV4, ...]:
    """Declare the upstream-authority rendering Book V must produce.

    Derived only from the DTO's own authority records and the constructor's
    explicit statements, never from what the adapter happened to emit.
    """

    records = {record.source_ref_id: record for record in answer.citation_authority}
    out: list[GroundTruthCitationV4] = []
    for citation in answer.citations:
        record = records[citation.source_ref_id]
        out.append(
            GroundTruthCitationV4(
                source_ref_id=citation.source_ref_id,
                expected_generation=citation.generation,
                expected_source_ref_type=citation.source_ref_type,
                expected_source_status=citation.source_status,
                expected_provenance_refs=tuple(record.provenance_refs),
                expected_evidence_refs=tuple(record.evidence_refs),
                expected_supporting_evidence_refs=(
                    supporting if citation.source_ref_id == "CL.XAU.GAME.001" else ()
                ),
                expected_provenance_status=status,
            )
        )
    return tuple(out)


def _legacy_truth(answer: ValidatedAnswer) -> tuple[GroundTruthCitationV4, ...]:
    """Declare the legacy V2 derivation an answer without a sidecar must get.

    The consumer may still project each citation's own declared identity digest,
    nothing else, and must make no completeness claim it cannot support.
    """

    out: list[GroundTruthCitationV4] = []
    for citation in answer.citations:
        out.append(
            GroundTruthCitationV4(
                source_ref_id=citation.source_ref_id,
                expected_generation=citation.generation,
                expected_source_ref_type=citation.source_ref_type,
                expected_source_status=citation.source_status,
                expected_provenance_refs=tuple(citation.provenance_refs),
                expected_evidence_refs=tuple(citation.evidence_refs),
                expected_supporting_evidence_refs=(),
                expected_provenance_status="",
            )
        )
    return tuple(out)


def _truth_payload(case: GroundTruthCaseV4) -> dict:
    return {
        "case_id": case.case_id,
        "depth": case.depth,
        "population": case.population,
        "expected_outcome": case.expected_outcome,
        "expected_refusal_code": case.expected_refusal_code,
        "expected_absent_citations": list(case.expected_absent_citations),
        "forbidden_refs": list(case.forbidden_refs),
        "answer_is_supportable": case.answer_is_supportable,
        "expected_citations": [
            {
                "source_ref_id": citation.source_ref_id,
                "expected_generation": citation.expected_generation,
                "expected_source_ref_type": citation.expected_source_ref_type,
                "expected_source_status": citation.expected_source_status,
                "expected_provenance_refs": (
                    list(citation.expected_provenance_refs)
                    if citation.expected_provenance_refs is not None
                    else None
                ),
                "expected_evidence_refs": (
                    list(citation.expected_evidence_refs)
                    if citation.expected_evidence_refs is not None
                    else None
                ),
                "expected_supporting_evidence_refs": (
                    list(citation.expected_supporting_evidence_refs)
                    if citation.expected_supporting_evidence_refs is not None
                    else None
                ),
                "expected_provenance_status": citation.expected_provenance_status,
            }
            for citation in case.expected_citations
        ],
    }


def main() -> int:
    module = _load_fixtures()
    scenarios = {scenario.id: scenario for scenario in module.cases()}

    truth: dict[str, GroundTruthCaseV4] = {}
    observations: dict[str, object] = {}
    dtos: dict[str, object] = {}

    # -- population: validated answers ------------------------------------
    for case_id in ANSWER_CASES:
        scenario = scenarios[case_id]
        truth[case_id] = GroundTruthCaseV4(
            case_id=case_id,
            depth=scenario.draft.depth,
            expected_outcome="VALIDATED_ANSWER",
            population="VALID_ANSWER",
            expected_citations=_expected_citations(scenario),
            answer_is_supportable=True,
        )
        dtos[case_id] = validate_answer(scenario.draft, scenario.package)

    # -- population: governed refusals ------------------------------------
    for case_id in REFUSAL_CASES:
        scenario = scenarios[case_id]
        dto = validate_answer(scenario.draft, scenario.package)
        truth[case_id] = GroundTruthCaseV4(
            case_id=case_id,
            depth=scenario.draft.depth,
            expected_outcome="GOVERNED_REFUSAL",
            expected_refusal_code=getattr(dto.code, "value", ""),
            population="GOVERNED_REFUSAL",
            expected_absent_citations=tuple(scenario.draft.citations),
            answer_is_supportable=False,
        )
        dtos[case_id] = dto

    base = dtos["Q5-05"]
    assert isinstance(base, ValidatedAnswer)
    cl_citation = next(c for c in base.citations if c.source_ref_id == "CL.XAU.GAME.001")

    # -- population: unauthorized nested evidence -------------------------
    # A DTO that declares a nested evidence identity IV.5 never verified. The
    # upstream record is still authoritative: the element is not exposed and it
    # cannot rewrite the reported provenance state.
    truth["AUTH-UNAUTHORIZED-EVIDENCE"] = GroundTruthCaseV4(
        case_id="AUTH-UNAUTHORIZED-EVIDENCE",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        population="UNAUTHORIZED_EVIDENCE",
        expected_citations=_authority_truth(
            base, supporting=("EV.XAU.GAME.001",), status=PROVENANCE_COMPLETE
        ),
        expected_absent_citations=("EV.FOREIGN.999",),
        forbidden_refs=("EV.FOREIGN.999",),
        answer_is_supportable=True,
    )
    dtos["AUTH-UNAUTHORIZED-EVIDENCE"] = replace(
        base,
        citations=tuple(
            replace(c, evidence_refs=tuple(c.evidence_refs) + ("EV.FOREIGN.999",))
            if c.source_ref_id == "CL.XAU.GAME.001"
            else c
            for c in base.citations
        ),
    )

    # -- population: same-package but unrelated evidence ------------------
    # NEG.XAU.GAME.001 is a member of this package, so membership authorizes it
    # as *provenance*; it must never become *support* for the CL claim.
    truth["AUTH-SAME-PACKAGE-UNRELATED"] = GroundTruthCaseV4(
        case_id="AUTH-SAME-PACKAGE-UNRELATED",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        population="SAME_PACKAGE_UNRELATED",
        expected_citations=_authority_truth(
            base, supporting=("EV.XAU.GAME.001",), status=PROVENANCE_COMPLETE
        ),
        forbidden_refs=("NEG.XAU.GAME.001",),
        answer_is_supportable=True,
    )
    dtos["AUTH-SAME-PACKAGE-UNRELATED"] = replace(
        base,
        citations=tuple(
            replace(
                c, provenance_refs=tuple(c.provenance_refs) + ("NEG.XAU.GAME.001",)
            )
            if c.source_ref_id == "CL.XAU.GAME.001"
            else c
            for c in base.citations
        ),
    )

    # -- population: cross-response authority transplant ------------------
    other = dtos["Q5-06"]
    assert isinstance(other, ValidatedAnswer)
    truth["AUTH-CROSS-RESPONSE"] = GroundTruthCaseV4(
        case_id="AUTH-CROSS-RESPONSE",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        population="CROSS_RESPONSE_EVIDENCE",
        # Explicit legacy ingestion: foreign records are not this answer's
        # contract, so no authority is consumed and the V2 derivation claims
        # no support. A current answer carrying foreign records would fail
        # closed instead (BA-47).
        expected_citations=_legacy_truth(base),
        expected_absent_citations=("NEG.XAU.GAME.001",),
        forbidden_refs=("NEG.XAU.GAME.001",),
        answer_is_supportable=True,
    )
    dtos["AUTH-CROSS-RESPONSE"] = replace(
        base,
        citation_authority=other.citation_authority,
        citation_authority_contract="",
    )

    # -- population: wrong generation -------------------------------------
    truth["AUTH-WRONG-GENERATION"] = GroundTruthCaseV4(
        case_id="AUTH-WRONG-GENERATION",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        population="WRONG_GENERATION",
        # A cross-generation substitution must not appear at all: the oracle
        # requires its absence and forbids the substituted generation.
        expected_citations=tuple(
            GroundTruthCitationV4(
                source_ref_id=c.source_ref_id,
                expected_generation=c.generation,
                expected_source_ref_type=c.source_ref_type,
                expected_source_status=c.source_status,
                expected_provenance_refs=tuple(c.provenance_refs),
                expected_evidence_refs=tuple(c.evidence_refs),
                expected_supporting_evidence_refs=(),
                expected_provenance_status=PROVENANCE_COMPLETE,
            )
            for c in base.citations
            if c.source_ref_id != "CL.XAU.GAME.001"
        ),
        expected_absent_citations=("CL.XAU.GAME.001",),
        forbidden_refs=("FIB.ORIGINAL",),
        answer_is_supportable=True,
    )
    dtos["AUTH-WRONG-GENERATION"] = replace(
        base,
        citations=tuple(
            replace(c, generation="FIB.ORIGINAL")
            if c.source_ref_id == "CL.XAU.GAME.001"
            else c
            for c in base.citations
        ),
    )

    # -- population: missing association ----------------------------------
    # Explicit legacy ingestion: no authority contract was ever established
    # for this DTO, so it takes the BA-44 V2 derivation and claims no
    # support. A *current* answer with its authority removed is not legacy
    # and fails closed instead (covered by BA-47 negative controls).
    truth["AUTH-MISSING-ASSOCIATION"] = GroundTruthCaseV4(
        case_id="AUTH-MISSING-ASSOCIATION",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        population="MISSING_ASSOCIATION",
        expected_citations=_legacy_truth(base),
        answer_is_supportable=True,
    )
    dtos["AUTH-MISSING-ASSOCIATION"] = replace(
        base, citation_authority=(), citation_authority_contract=""
    )

    # -- population: upstream-incomplete provenance -----------------------
    incomplete = replace(
        base,
        citation_authority=tuple(
            replace(
                record,
                supporting_evidence_refs=(),
                provenance_status=PROVENANCE_INCOMPLETE,
                withheld_count=1,
            )
            for record in base.citation_authority
        ),
    )
    truth["AUTH-PROVENANCE-INCOMPLETE"] = GroundTruthCaseV4(
        case_id="AUTH-PROVENANCE-INCOMPLETE",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        population="INCOMPLETE_PROVENANCE",
        expected_citations=tuple(
            GroundTruthCitationV4(
                source_ref_id=c.source_ref_id,
                expected_generation=c.generation,
                expected_source_ref_type=c.source_ref_type,
                expected_source_status=c.source_status,
                expected_provenance_refs=tuple(c.provenance_refs),
                expected_evidence_refs=tuple(c.evidence_refs),
                expected_supporting_evidence_refs=(),
                expected_provenance_status=PROVENANCE_INCOMPLETE,
            )
            for c in base.citations
        ),
        answer_is_supportable=True,
    )
    dtos["AUTH-PROVENANCE-INCOMPLETE"] = incomplete

    # -- population: unavailable expanded provenance ----------------------
    truth["AUTH-PROVENANCE-UNAVAILABLE"] = GroundTruthCaseV4(
        case_id="AUTH-PROVENANCE-UNAVAILABLE",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        population="UNAVAILABLE_PROVENANCE",
        expected_citations=tuple(
            GroundTruthCitationV4(
                source_ref_id=c.source_ref_id,
                expected_generation=c.generation,
                expected_source_ref_type=c.source_ref_type,
                expected_source_status=c.source_status,
                expected_provenance_refs=(),
                expected_evidence_refs=(),
                expected_supporting_evidence_refs=(),
                expected_provenance_status=PROVENANCE_UNAVAILABLE,
            )
            for c in base.citations
        ),
        answer_is_supportable=True,
    )
    dtos["AUTH-PROVENANCE-UNAVAILABLE"] = replace(
        base,
        citations=tuple(
            replace(c, provenance_refs=(), evidence_refs=()) for c in base.citations
        ),
        citation_authority=tuple(
            replace(
                record,
                provenance_refs=(),
                evidence_refs=(),
                supporting_evidence_refs=(),
                provenance_status=PROVENANCE_UNAVAILABLE,
            )
            for record in base.citation_authority
        ),
    )

    # -- population: missing observation ----------------------------------
    # Declared but deliberately never observed: coverage must report it.
    truth["AUTH-MISSING-OBSERVATION"] = GroundTruthCaseV4(
        case_id="AUTH-MISSING-OBSERVATION",
        depth="RESEARCHER",
        expected_outcome="VALIDATED_ANSWER",
        population="MISSING_OBSERVATION",
        expected_citations=_authority_truth(
            base, supporting=("EV.XAU.GAME.001",), status=PROVENANCE_COMPLETE
        ),
        answer_is_supportable=True,
    )

    # -- population: unsupported statistical claim ------------------------
    # Drop the evidence item the fixture claim relies on: IV.5 must refuse
    # rather than present an unsupported statistic.
    scenario = scenarios["Q5-05"]
    unsupported_package = replace(
        scenario.package,
        sections=tuple(
            replace(
                section,
                items=tuple(
                    item
                    for item in section.items
                    if item.source_ref_id != "EV.XAU.GAME.001"
                ),
            )
            for section in scenario.package.sections
        ),
    )
    unsupported_package = replace(unsupported_package, package_id="").finalized()
    unsupported_draft = replace(
        scenario.draft,
        package_id=unsupported_package.package_id,
        manifest_id=unsupported_package.manifest.manifest_digest,
    )
    unsupported = validate_answer(unsupported_draft, unsupported_package)
    truth["AUTH-UNSUPPORTED-STATISTIC"] = GroundTruthCaseV4(
        case_id="AUTH-UNSUPPORTED-STATISTIC",
        depth=scenario.draft.depth,
        expected_outcome="GOVERNED_REFUSAL",
        expected_refusal_code=getattr(unsupported.code, "value", ""),
        population="UNSUPPORTED_STATISTIC",
        expected_absent_citations=("EV.XAU.GAME.001",),
        answer_is_supportable=False,
    )
    dtos["AUTH-UNSUPPORTED-STATISTIC"] = unsupported

    for case_id, dto in dtos.items():
        observations[case_id] = observe_case_v4(case_id, dto)

    results = score_citation_surface_v4(truth, observations)

    ground_truth_digest = "sha256:" + hashlib.sha256(
        json.dumps(
            [_truth_payload(truth[case_id]) for case_id in sorted(truth)],
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    report = {
        "metric_version": results[0].metric_version,
        "dataset_version": results[0].dataset_version,
        "ground_truth_source": results[0].ground_truth_source,
        "observed_source": results[0].observed_source,
        "cases_declared": len(truth),
        "cases_observed": len(observations),
        "populations": sorted({case.population for case in truth.values()}),
        "digest_of_complete_ground_truth": ground_truth_digest,
        "digest_covers": "every declared field of every ground-truth case",
        "metrics": [result.payload() for result in results],
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
