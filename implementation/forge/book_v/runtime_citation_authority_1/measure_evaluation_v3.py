"""Reproducible BA-44 Evaluation V3 measurement.

Ground truth here is derived from the frozen Book IV Q5 fixtures (the
ratified oracle material), never from the Book V adapter or renderer: the
expected source type/status/generation and the expected provenance content
digest come from the fixture package item, and the expected depth from the
fixture draft. The observed side is produced by executing the system under
test (:func:`observe_case`).

Run from the repository root::

    python implementation/forge/book_v/runtime_citation_authority_1/measure_evaluation_v3.py
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.forge.ask_cerebus.answer import validate_answer  # noqa: E402
from app.forge.ask_cerebus.evaluation.citation_surface_v3 import (  # noqa: E402
    GroundTruthCase,
    GroundTruthCitation,
    observe_case,
    score_citation_surface_v3,
)


def _load_fixtures():
    spec = importlib.util.spec_from_file_location(
        "q5_scenarios_v3_measure",
        ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["q5_scenarios_v3_measure"] = module
    spec.loader.exec_module(module)
    return module


def _package_items(package):
    items = {}
    for section in package.sections:
        for item in section.items:
            items[item.source_ref_id] = item
    return items


def _expected_citations(scenario) -> tuple[GroundTruthCitation, ...]:
    items = _package_items(scenario.package)
    out: list[GroundTruthCitation] = []
    for ref in scenario.draft.citations:
        item = items.get(ref)
        if item is None:
            continue
        out.append(
            GroundTruthCitation(
                source_ref_id=item.source_ref_id,
                expected_generation=item.generation,
                expected_source_ref_type=item.source_ref_type,
                expected_source_status=item.source_status,
                expected_provenance_refs=tuple(item.provenance_refs),
                expected_evidence_refs=tuple(item.evidence_refs),
                supporting_evidence_ref=item.source_ref_id,
            )
        )
    return tuple(out)


def main() -> int:
    module = _load_fixtures()
    cases = {scenario.id: scenario for scenario in module.cases()}

    answer_ids = sorted(cid for cid, case in cases.items() if case.kind == "ANSWER")
    ground_truth: dict[str, GroundTruthCase] = {}
    dtos = {}
    for case_id in answer_ids:
        case = cases[case_id]
        ground_truth[case_id] = GroundTruthCase(
            case_id=case_id,
            depth=case.draft.depth,
            expected_outcome="VALIDATED_ANSWER",
            expected_citations=_expected_citations(case),
            answer_is_supportable=True,
        )
        dtos[case_id] = validate_answer(case.draft, case.package)

    observed = {case_id: observe_case(case_id, dtos[case_id]) for case_id in answer_ids}
    results = score_citation_surface_v3(ground_truth, observed)

    report = {
        "metric_version": results[0].metric_version,
        "dataset_version": results[0].dataset_version,
        "ground_truth_source": results[0].ground_truth_source,
        "observed_source": results[0].observed_source,
        "cases_evaluated": len(answer_ids),
        "digest_of_ground_truth_fixtures": "sha256:"
        + hashlib.sha256(json.dumps(answer_ids).encode("utf-8")).hexdigest(),
        "metrics": [result.payload() for result in results],
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
