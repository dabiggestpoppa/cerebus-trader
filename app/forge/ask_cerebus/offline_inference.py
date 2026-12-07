"""Deterministic offline inference for the connected Ask CEREBUS path.

The connected endpoint reaches the *real* GatewayService and the *real* IV.5
validator. This module only supplies the provider: a deterministic provider
that returns a structured draft composed from the authorized package, with no
network, no credential, no randomness and no wall clock.

The draft is derived from the package rather than invented, so it can never
assert a fact the package does not carry. Its only variation is governed:

- when the package reports ``MISSING_EVIDENCE``, the claim asserts a concrete
  result citing the candidate claim, which is exactly the condition IV.5 must
  refuse (insufficient evidence). The refusal therefore comes from the real
  validator, not from this module;
- otherwise the claim restates the package's own context and cites its own
  primary reference;
- a numeric link is attached only when an EVIDENCE item in the package is
  admissible for numeric citation (`numeric_ref_is_admissible`).
"""

from __future__ import annotations

from typing import Any

from app.forge.ask_cerebus.llm_gateway.fake import FakeScript, GatewayFakeLLM
from app.forge.ask_cerebus.llm_gateway.request import numeric_ref_is_admissible
from app.forge.providers.errors import ProviderConfigurationError

GENERIC_TEXT = "The authorized package supplies the context for this answer."
UNSUPPORTED_CLAIM_TEXT = (
    "The cited claim reports a 40 percent result for this market."
)

#: Non-substantive item types: never used as the citable primary reference.
_NON_SUBSTANTIVE = frozenset(
    {
        "QUERY_CONTRACT",
        "QUERY_PLAN",
        "LIMITATION",
        "MISSING_EVIDENCE",
        "GENERAL_ALLOWANCE",
        "NEGATIVE",
    }
)

_PREFERRED = ("TERM", "MODEL", "CLAIM", "SETUP", "EVIDENCE", "INTELLIGENCE", "GENERAL")


def items(package: Any) -> tuple[Any, ...]:
    return tuple(item for section in package.sections for item in section.items)


def primary_item(package: Any) -> Any | None:
    ranked = [
        item
        for item in items(package)
        if item.source_ref_id and item.source_ref_type not in _NON_SUBSTANTIVE
    ]
    for preferred in _PREFERRED:
        for item in ranked:
            if item.source_ref_type == preferred:
                return item
    if ranked:
        return ranked[0]
    return None


def limitation_statuses(package: Any) -> list[str]:
    return [
        item.source_status or item.source_ref_id
        for item in items(package)
        if item.source_ref_type == "LIMITATION" and (item.source_status or item.source_ref_id)
    ]


#: Fact keys whose value a claim may reproduce verbatim (IV.5 numeric law).
_NUMERIC_FACT_KEYS = (
    "result_value",
    "result",
    "value",
    "sample_size",
    "n",
)


def _numeric_link(package: Any) -> dict[str, Any] | None:
    """The first authorized numeric value in the package, verbatim.

    The value is copied from the package fact, never invented, so IV.5's
    numeric validator can match it exactly.
    """

    # IV.4 admits a numeric link only against an authorized EVIDENCE item, so
    # that is the reference the link must carry.
    evidence_ref = next(
        (
            item.source_ref_id
            for item in items(package)
            if item.source_ref_type == "EVIDENCE"
            and item.source_ref_id
            and numeric_ref_is_admissible(package, item.source_ref_id)
        ),
        None,
    )
    if evidence_ref is None:
        return None
    # IV.5 compares the link against the numeric facts the admitted package
    # resolves for that reference. Copy the first authorized value verbatim.
    for item in items(package):
        if item.source_ref_type not in {"CLAIM", "EVIDENCE"}:
            continue
        for fact in item.facts:
            if fact.key not in _NUMERIC_FACT_KEYS or not fact.value_text:
                continue
            return {
                "value_text": fact.value_text,
                "source_ref_id": evidence_ref,
                "unit": fact.unit or "",
            }
    return None


def build_offline_draft(package: Any) -> dict[str, Any]:
    """Compose a structured draft from the authorized package alone."""

    entry = primary_item(package)
    ref = entry.source_ref_id if entry is not None else ""
    missing_evidence = any(
        item.source_ref_type == "MISSING_EVIDENCE" for item in items(package)
    )

    numeric = _numeric_link(package)
    # A numeric claim is cited to the same authorized evidence item that
    # carries the number (IV.5 citation/numeric agreement).
    if numeric is not None and not missing_evidence:
        ref = numeric["source_ref_id"]
        entry = next(
            (item for item in items(package) if item.source_ref_id == ref), entry
        )
    claims: list[dict[str, Any]] = []
    citations: list[str] = []
    if ref:
        text = UNSUPPORTED_CLAIM_TEXT if missing_evidence else GENERIC_TEXT
        if numeric is not None and not missing_evidence:
            text = (
                "The authorized package reports "
                f"{numeric['value_text']} for this question."
            )
        claims.append(
            {
                "text": text,
                "source_refs": [ref],
                "epistemic_label": (
                    entry.epistemic_label.value if entry is not None else ""
                ),
            }
        )
        citations.append(ref)

    numbers: list[dict[str, Any]] = [numeric] if numeric is not None else []

    return {
        "sections": [
            {
                "heading": "Authorized context",
                "bullets": ["Explain only the supplied package context."],
            }
        ],
        "claims": claims,
        "citations": citations,
        "numbers": numbers,
        "uncertainties": [],
        "refusals": limitation_statuses(package),
        "proposed_prose": "Composed only from the authorized package.",
    }


class OfflineDeterministicProvider(GatewayFakeLLM):
    """Scripted provider whose script is derived from the package it is given.

    It still satisfies the frozen Book II LLMProvider port; the gateway builds
    and admits the draft exactly as it would from any provider response.
    """

    def __init__(self, script: dict[str, Any]) -> None:
        super().__init__(
            provider_name="offline-deterministic",
            model="deterministic-offline-v1",
            scripts=(FakeScript(draft=script),),
        )


def offline_provider_for(package: Any) -> OfflineDeterministicProvider:
    """Build the deterministic provider for one authorized package."""

    if not hasattr(package, "sections"):
        raise ProviderConfigurationError(
            "offline inference requires an authorized context package"
        )
    return OfflineDeterministicProvider(build_offline_draft(package))


__all__ = [
    "GENERIC_TEXT",
    "OfflineDeterministicProvider",
    "build_offline_draft",
    "items",
    "limitation_statuses",
    "offline_provider_for",
    "primary_item",
]
