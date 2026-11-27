"""BA-44 reproduction drivers (commit 1 of the BA-44 ladder).

These drivers reproduce the runtime authorization defect BA-43 left in place:

* a nested reference belonging to a *different* validated answer was rendered
  because it was a member of the global Q5 fixture corpus, and
* the Book V runtime imported that corpus at module import time.

They assert the corrected behavior, so they fail before the correction commits
and pass from the correction onward. Item 1 is also present permanently in
``tests/test_forge_book_v_runtime_citation_authority.py``.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

from app.forge.ask_cerebus.answer.enums import AnswerDepth, SectionId
from app.forge.ask_cerebus.answer.schema import (
    AnswerClaim,
    CitationRef,
    FinalResponseRecord,
    ValidatedAnswer,
)
from app.forge.ask_cerebus.answer.enums import AnswerOutcome
from app.forge.ask_cerebus.answer.versions import (
    ANSWER_RECORD_V1,
    ANSWER_SECTION_SCHEMA_V1,
    ASK_ANSWER_CONTRACT_V1,
    VALIDATOR_SET_V1,
)
from app.forge.book_v.presentation.adapter import PresentationAdapter
from app.forge.book_v.presentation.citation_policy import (
    ReferenceSafety,
    answer_reference_surface,
    classify_reference,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    "q5_scenarios_repro",
    ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
)
assert _spec is not None and _spec.loader is not None
_q5 = importlib.util.module_from_spec(_spec)
sys.modules["q5_scenarios_repro"] = _q5
_spec.loader.exec_module(_q5)

Q5_CASES = {scenario.id: scenario for scenario in _q5.cases()}


def _q5_global_membership(ref: str) -> bool:
    """The superseded BA-43 rule, reproduced here to demonstrate the defect."""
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


def _record(depth: str) -> FinalResponseRecord:
    return FinalResponseRecord(
        record_version=ANSWER_RECORD_V1,
        outcome=AnswerOutcome.VALIDATED_ANSWER,
        answer_id="ANS." + "0" * 32,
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


def _answer(citation: CitationRef, identities: tuple[tuple[str, str], ...]) -> ValidatedAnswer:
    claims = tuple(
        AnswerClaim(
            claim_id=f"CLM.{index:02d}",
            text="Authorized context for BA-44 reproduction.",
            section_id=SectionId.MODEL_LAYER,
            epistemic_label="CANONICAL",
            layer="L2",
            generation=generation,
            source_refs=(ref,),
        )
        for index, (ref, generation) in enumerate(identities)
    )
    return ValidatedAnswer(
        answer_id="ANS." + "0" * 32,
        depth=AnswerDepth.RESEARCHER,
        sections=(),
        claims=claims,
        citations=(citation,),
        numbers=(),
        limitations=(),
        as_of="",
        record=_record("RESEARCHER"),
    )


def test_bv_auth_q5_global_membership_cross_response_defect() -> None:
    """Reference B of Q5 scenario 5 is not authorized for answer A (Q5-01)."""
    reference_a = "TERM.REKEY"
    reference_b = "EV.XAU.GAME.002"
    assert _q5_global_membership(reference_a)
    assert _q5_global_membership(reference_b)

    answer_a = _answer(
        CitationRef(
            source_ref_id="CL.XAU.GAME.001",
            source_ref_type="CLAIM",
            source_status="VALIDATED",
            provenance_refs=(reference_a, reference_b),
            evidence_refs=(),
            generation="XAU.GAME",
        ),
        ((reference_a, "XAU.GAME"),),
    )
    surface_a = answer_reference_surface(answer_a)
    assert classify_reference(reference_a, surface_a) is ReferenceSafety.SAFE_AUTHORIZED
    assert classify_reference(reference_b, surface_a) is ReferenceSafety.UNKNOWN_AUTHORIZATION

    out = PresentationAdapter().present(answer_a)
    rendered = [c for c in out.citations if c.source_ref_id == "CL.XAU.GAME.001"]
    assert len(rendered) == 1
    assert rendered[0].provenance_refs == (reference_a,)
    assert reference_b not in rendered[0].provenance_refs


def test_bv_auth_no_runtime_q5_fixture_import() -> None:
    """Book V runtime code neither imports nor references the Q5 fixtures."""
    for path in sorted((ROOT / "app/forge/book_v").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "bloc_iv_5" not in text, path
        assert "implementation/forge/book_iv" not in text, path
        assert "import importlib" not in text, path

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
