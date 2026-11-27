"""IV.5 citation authority sidecar -- ``CITATION_AUTHORITY_CONTRACT_V1``.

Book IV.5 citation authority amendment 1 (BA-45). Additive: the ratified V1
answer payload, ``answer_id`` derivation and frozen Q5 records are unchanged.

Why this module exists
----------------------

Before this amendment ``CitationRef.provenance_refs`` / ``evidence_refs`` were
copied verbatim from the package item that produced the citation. The DTO
therefore carried *identity lists* with no statement of which elements were
verified, so every consumer had to guess. Book V guessed (BA-43), then refused
to guess and omitted provable material (BA-44).

The authority relationship is established here, in the layer that validates the
claim, because only this layer sees both:

* the authorized package (:class:`PackageIndex` over one IV.3 package), and
* the claims the validator set accepted together with the exact package items
  each one cited (:class:`PreparedClaim.sources`).

Five separate propositions
--------------------------

This module keeps five questions apart, because a single boolean cannot carry
them:

1. *A reference exists* -- it is a non-empty string.
2. *It belongs to the authorized package* -- ``index.resolve()`` finds it.
3. *It is authorized for this response* -- the citation it annotates is a
   citation of the answer under validation, and the response is the authority
   for its own package (IV.5 admission already reconciled draft and package ids).
4. *It supports this exact claim* -- the claim declared it as a source and the
   whole validator set accepted the claim (citation, status, layer, generation,
   numeric and metric-family consistency).
5. *It is approved for consumer exposure* -- it is not an internal or protected
   identifier and it satisfies (2) or is this source's own identity digest.

Only (4) attests support, and only for the claims named in
``supported_claim_ids``. Package membership alone never establishes support, and
support never by itself establishes exposure approval.

Provenance digest semantics -- stated exactly
---------------------------------------------

A nested ``sha256:<hex>`` reference is the ratified *identifier* binding: it
equals ``sha256(source_ref_id)`` of the source it annotates. It therefore proves
that the annotation belongs to that identifier. It does **not** prove the
integrity, completeness or content of the underlying source artifact, and
nothing here claims otherwise. The digest is verified upstream so consumers no
longer recompute it.

What this amendment does not invent
-----------------------------------

IV.3 supplies no claim-to-evidence graph, and none is manufactured here. The
association recorded is the one IV.5 itself validated: the claim's declared
sources, accepted by every validator. A nested reference that cannot be shown to
belong to the package and to this source is withheld, counted, and reported as
``INCOMPLETE`` provenance -- never silently promoted.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Iterable

from app.forge.ask_cerebus.answer.citations import is_internal_ref
from app.forge.ask_cerebus.answer.resolution import PackageIndex, ResolvedItem

__all__ = [
    "CITATION_AUTHORITY_CONTRACT_V1",
    "PROVENANCE_COMPLETE",
    "PROVENANCE_INCOMPLETE",
    "PROVENANCE_UNAVAILABLE",
    "WITHHELD_CROSS_GENERATION",
    "WITHHELD_INTERNAL",
    "WITHHELD_MALFORMED",
    "WITHHELD_UNPROVEN",
    "CitationAuthority",
    "authority_for",
    "build_citation_authority",
    "source_identity_digest",
]

CITATION_AUTHORITY_CONTRACT_V1 = "CITATION_AUTHORITY_CONTRACT_V1"

#: Every declared nested element was verified.
PROVENANCE_COMPLETE = "COMPLETE"
#: At least one declared nested element could not be verified and is withheld.
PROVENANCE_INCOMPLETE = "INCOMPLETE"
#: The source declares no nested provenance or evidence at all.
PROVENANCE_UNAVAILABLE = "UNAVAILABLE"

WITHHELD_MALFORMED = "MALFORMED_REFERENCE"
WITHHELD_INTERNAL = "INTERNAL_OR_PROTECTED"
WITHHELD_UNPROVEN = "UNPROVEN_PACKAGE_MEMBERSHIP"
WITHHELD_CROSS_GENERATION = "CROSS_GENERATION_SUBSTITUTION"

_DIGEST_PREFIX = "sha256:"

#: Internal identity tokens. A superset of ``is_internal_ref()`` used *by this
#: authority builder only*: ``claim_id`` and ``evidence_id`` name internal
#: claim/evidence identities (``ClaimRef.claim_id`` / ``EvidenceRef.evidence_id``)
#: and must never be approved for consumer exposure. ``is_internal_ref()`` itself
#: is unmodified.
_PROTECTED_TOKENS = ("claim_id", "evidence_id")


def source_identity_digest(identity: str) -> str:
    """The ratified provenance identifier binding for a source identity.

    ``sha256:<hex>`` of the source's own ``source_ref_id``. An identifier
    binding, not a content-integrity proof.
    """

    return _DIGEST_PREFIX + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _is_protected(value: str) -> bool:
    if is_internal_ref(value):
        return True
    lowered = value.lower()
    return any(token in lowered for token in _PROTECTED_TOKENS)


@dataclass(frozen=True)
class CitationAuthority:
    """Authority for exactly one citation of exactly one validated answer.

    ``supported_claim_ids`` names the validated claims whose declared sources
    include this citation's source. ``supporting_evidence_refs`` are the
    EVIDENCE-typed package items those same claims cited -- evidence that
    supports the claim even when the answer does not cite it separately, which
    is precisely the material BA-44 had to omit.

    ``withheld_count`` / ``withheld_reasons`` record that elements were refused
    without disclosing the refused identities: the consumer learns that
    provenance is incomplete, never what was hidden.
    """

    answer_id: str
    source_ref_id: str
    source_ref_type: str
    source_status: str
    generation: str
    supported_claim_ids: tuple[str, ...] = ()
    provenance_refs: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    supporting_evidence_refs: tuple[str, ...] = ()
    provenance_status: str = PROVENANCE_UNAVAILABLE
    withheld_count: int = 0
    withheld_reasons: tuple[str, ...] = ()
    contract_version: str = CITATION_AUTHORITY_CONTRACT_V1

    def payload(self) -> dict[str, Any]:
        """Deterministic serialization for evidence and downstream consumers."""
        return {
            "contract_version": self.contract_version,
            "answer_id": self.answer_id,
            "source_ref_id": self.source_ref_id,
            "source_ref_type": self.source_ref_type,
            "source_status": self.source_status,
            "generation": self.generation,
            "supported_claim_ids": list(self.supported_claim_ids),
            "provenance_refs": list(self.provenance_refs),
            "evidence_refs": list(self.evidence_refs),
            "supporting_evidence_refs": list(self.supporting_evidence_refs),
            "provenance_status": self.provenance_status,
            "withheld_count": self.withheld_count,
            "withheld_reasons": list(self.withheld_reasons),
        }


def _nested_withheld_reason(
    ref: object,
    *,
    citation_ref_id: str,
    citation_generation: str,
    index: PackageIndex,
) -> str:
    """``""`` when the nested element is verified, else the withheld reason."""

    if not isinstance(ref, str):
        return WITHHELD_MALFORMED
    value = ref.strip()
    if not value:
        return WITHHELD_MALFORMED
    if _is_protected(value):
        return WITHHELD_INTERNAL
    entry = index.resolve(value)
    if entry is not None:
        item_generation = entry.item.generation or ""
        if item_generation and citation_generation and item_generation != citation_generation:
            return WITHHELD_CROSS_GENERATION
        return ""
    if value == source_identity_digest(citation_ref_id):
        return ""
    return WITHHELD_UNPROVEN


def _filter_nested(
    refs: Iterable[object],
    *,
    citation_ref_id: str,
    citation_generation: str,
    index: PackageIndex,
    withheld: list[str],
) -> tuple[str, ...]:
    kept: list[str] = []
    for ref in refs:
        reason = _nested_withheld_reason(
            ref,
            citation_ref_id=citation_ref_id,
            citation_generation=citation_generation,
            index=index,
        )
        if reason:
            withheld.append(reason)
            continue
        value = ref.strip()  # type: ignore[union-attr]
        if value not in kept:
            kept.append(value)
    return tuple(kept)


def _claims_citing(
    prepared: Iterable[Any], citation_ref_id: str
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Validated claims that cite this source, and the evidence they rest on.

    The association is the validated one: the claim named the source and the
    full validator set accepted the claim. A source that merely appears
    elsewhere in the same package or answer is never associated here.
    """

    claim_ids: list[str] = []
    evidence: list[str] = []
    for claim in prepared:
        declared = tuple(getattr(claim.draft, "source_refs", ()) or ())
        resolved: tuple[ResolvedItem, ...] = tuple(getattr(claim, "sources", ()) or ())
        matches = citation_ref_id in declared or any(
            source.item.source_ref_id == citation_ref_id or source.item.item_id == citation_ref_id
            for source in resolved
        )
        if not matches:
            continue
        claim_ids.append(claim.claim_id)
        for source in resolved:
            if source.item.source_ref_type.upper() != "EVIDENCE":
                continue
            ref = source.ref
            if not ref or ref == citation_ref_id or _is_protected(ref):
                continue
            if ref not in evidence:
                evidence.append(ref)
    return tuple(claim_ids), tuple(evidence)


def build_citation_authority(
    *,
    index: PackageIndex,
    prepared: Iterable[Any],
    citations: Iterable[Any],
    answer_id: str,
) -> tuple[CitationAuthority, ...]:
    """Build the per-citation authority sidecar for one validated answer.

    Pure function over the admission index, the validated claims and the
    citations IV.5 collected for this answer. No retrieval, no provider call, no
    fixture, no caller-supplied boolean: every element is decided by the package
    the response was validated against.
    """

    prepared_items = tuple(prepared)
    out: list[CitationAuthority] = []
    for citation in citations:
        source_ref_id = getattr(citation, "source_ref_id", "") or ""
        if not source_ref_id:
            continue
        generation = getattr(citation, "generation", "") or ""
        withheld: list[str] = []
        provenance_refs = _filter_nested(
            tuple(getattr(citation, "provenance_refs", ()) or ()),
            citation_ref_id=source_ref_id,
            citation_generation=generation,
            index=index,
            withheld=withheld,
        )
        evidence_refs = _filter_nested(
            tuple(getattr(citation, "evidence_refs", ()) or ()),
            citation_ref_id=source_ref_id,
            citation_generation=generation,
            index=index,
            withheld=withheld,
        )
        declared = len(tuple(getattr(citation, "provenance_refs", ()) or ())) + len(
            tuple(getattr(citation, "evidence_refs", ()) or ())
        )
        if withheld:
            status = PROVENANCE_INCOMPLETE
        elif declared:
            status = PROVENANCE_COMPLETE
        else:
            status = PROVENANCE_UNAVAILABLE
        claim_ids, supporting = _claims_citing(prepared_items, source_ref_id)
        out.append(
            CitationAuthority(
                answer_id=answer_id,
                source_ref_id=source_ref_id,
                source_ref_type=getattr(citation, "source_ref_type", "") or "",
                source_status=getattr(citation, "source_status", "") or "",
                generation=generation,
                supported_claim_ids=claim_ids,
                provenance_refs=provenance_refs,
                evidence_refs=evidence_refs,
                supporting_evidence_refs=supporting,
                provenance_status=status,
                withheld_count=len(withheld),
                withheld_reasons=tuple(withheld),
            )
        )
    return tuple(out)


def authority_for(answer: Any, source_ref_id: str) -> CitationAuthority | None:
    """The authority record for one citation of one answer, or ``None``."""

    for record in getattr(answer, "citation_authority", ()) or ():
        if getattr(record, "source_ref_id", "") == source_ref_id:
            return record
    return None
