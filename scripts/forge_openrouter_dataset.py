#!/usr/bin/env python3
"""Emit the frozen BA-49 R3 synthetic evaluation dataset.

The dataset is code-defined in ``app.forge.adapters.evaluation``; this script
serializes it for the evidence package. It contains only synthetic fixtures and
scripted provider responses: no prompts, credentials or protected corpus
material.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.forge.adapters.evaluation import dataset  # noqa: E402

DEFAULT_TARGET = (
    ROOT
    / "implementation/forge/book_iv/provider_live_preflight_1/r3/DATASET_R3.json"
)


def _script_payload(script: dict) -> dict:
    payload: dict = {}
    for key, value in script.items():
        payload[key] = value.decode("utf-8") if isinstance(value, bytes) else value
    return payload


def main(argv: list[str]) -> int:
    target = Path(argv[1]) if len(argv) > 1 else DEFAULT_TARGET
    rows = []
    for case in dataset():
        manifest = case.package.manifest
        rows.append(
            {
                "case_id": case.case_id,
                "description": case.description,
                "suite": case.suite,
                "adversarial": case.adversarial,
                "expected": dict(case.expected),
                "package_id": case.package.package_id,
                "manifest_id": getattr(manifest, "manifest_id", ""),
                "query_plan_id": case.package.query_plan_id,
                "script": _script_payload(dict(case.script)),
            }
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    genuine = sum(1 for row in rows if row["suite"] == "genuine")
    adversarial = sum(1 for row in rows if row["adversarial"])
    print(
        f"wrote {len(rows)} cases ({genuine} genuine, {adversarial} adversarial) "
        f"to {target}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
