"""Book V-owned citation reference authorization policy (V1).

Governs which nested reference elements (``provenance_refs`` /
``evidence_refs``) may reach the Book V rendering surface. A reference is
renderable only when its safety AND its authorization are established: a
naming-pattern pass is not authorization.

This policy is Book V-owned. It does not read, modify, or weaken IV.5
``is_internal_ref()`` or ``CITATION_OUTSIDE_PACKAGE``; its internal-surface
coverage is a superset of the IV.5 surface, because it additionally rejects
the ``claim_id`` and ``evidence_id`` internal tokens that IV.5 does not list
(CITATION_REFERENCE_SAFETY_V1.md §6 residual risk).

Authorization basis:

The ratified reference surface is the membership set of reference IDs
produced by the frozen Book IV package fixtures
(implementation/forge/book_iv/bloc_iv_5/fixtures/). A reference element is
classified ``SAFE_AUTHORIZED`` only when it matches an authorized namespace
prefix AND is a member of that ratified surface. A prefix match alone is a
format rule, not membership evidence, and is insufficient for authorization.
References that cannot be proven authorized from the ratified surface are
classified ``UNKNOWN_AUTHORIZATION`` and omitted from the rendered surface
(fail closed).

Classifications:

* ``SAFE_AUTHORIZED`` - reference is in the ratified package reference
  surface and carries no internal-reference pattern; renderable.
* ``INTERNAL_OR_PROTECTED`` - internal token, path, alias, or UUID; never
  rendered.
* ``UNKNOWN_AUTHORIZATION`` - well-formed but not established as authorized;
  omitted from the rendered surface (incomplete provenance).
* ``MALFORMED`` - empty or non-string; omitted.

Policy version: ``BOOK_V_CITATION_REFERENCE_POLICY_V1``.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from enum import Enum
from pathlib import Path

__all__ = [
    "BOOK_V_CITATION_REFERENCE_POLICY_V1",
    "ReferenceSafety",
    "classify_reference",
    "is_renderable_reference",
]

BOOK_V_CITATION_REFERENCE_POLICY_V1 = "BOOK_V_CITATION_REFERENCE_POLICY_V1"

#: Repository root (cerebus-trader/), used to locate the frozen Book IV Q5
#: fixtures that constitute the ratified reference surface.
ROOT = Path(__file__).resolve().parents[4]

#: Ratified package reference namespace. Only references in this namespace
#: can be authorized for display. The namespace is the reference-id surface
#: produced by the frozen Book IV package fixtures
#: (implementation/forge/book_iv/bloc_iv_5/fixtures/); anything outside it is
#: UNKNOWN_AUTHORIZATION and is omitted from the rendered surface.
_AUTHORIZED_PREFIXES = (
    "CL.",        # claim references
    "EV.",        # evidence references
    "MOD.",       # model references
    "TERM.",      # terminology references
    "SETUP.",     # setup references
    "SNAP.",      # snapshot / intelligence references
    "GENERAL.",   # general-knowledge references
    "DOC.",       # document references
    "NEG.",       # negative-evidence references
    "QC.",        # query-contract references
    "LIM.",       # limitation references
    "PV.",        # ratified fixture provenance surface
)
#: Provenance content digests produced by the ratified package builder
#: (sha256 of an authorized source ref id). Not internal object identifiers.
_PROVENANCE_DIGEST_PREFIX = "sha256:"

#: Internal-reference surface. A superset of the IV.5 ``is_internal_ref()``
#: surface; IV.5 itself is unmodified and unweakened. ``claim_id`` and
#: ``evidence_id`` are added because they name internal claim / evidence
#: identities (ClaimRef.claim_id / EvidenceRef.evidence_id) that must never
#: be displayed.
_INTERNAL_PREFIXES = ("PKG.", "MFD.", "CTX.", "ROW.")
_INTERNAL_ITEM_PREFIXES = ("ITEM.", "ITEM:", "ITEM_")
_INTERNAL_TOKENS = (
    "object_id",
    "item_id",
    "row_id",
    "claim_id",
    "evidence_id",
    "table:",
    "sql:",
    "traceback",
    "../",
    "\\",
)
_UUID_PREFIX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-", re.IGNORECASE)


class ReferenceSafety(str, Enum):
    """Authorization/safety classification of a single reference element."""

    SAFE_AUTHORIZED = "safe_authorized"
    INTERNAL_OR_PROTECTED = "internal_or_protected"
    UNKNOWN_AUTHORIZATION = "unknown_authorization"
    MALFORMED = "malformed"


def _load_ratified_reference_surface() -> frozenset[str]:
    """Build the ratified membership set from the frozen Book IV Q5 fixtures.

    This is the independently verified membership set from the already
    authorized evidence package (Book IV bloc IV.5 fixtures). It is the
    authoritative basis for every ``SAFE_AUTHORIZED`` classification: a
    reference element is authorized only when it is a member of this set.
    No network calls, no provider lookups, and no hidden context are used.
    """
    refs: set[str] = set()
    spec = importlib.util.spec_from_file_location(
        "q5_ratified_surface",
        ROOT / "implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["q5_ratified_surface"] = module
    spec.loader.exec_module(module)
    for scenario in module.cases():
        package = scenario.package
        # ContextItem source_ref_ids plus their provenance / evidence refs.
        for section in getattr(package, "sections", ()):
            for item in getattr(section, "items", ()):
                refs.add(item.source_ref_id)
                refs.update(item.provenance_refs)
                refs.update(item.evidence_refs)
        # Draft claim source_refs, citation refs, and numeric link refs.
        draft = scenario.draft
        for claim in getattr(draft, "claims", ()):
            refs.update(claim.source_refs)
        refs.update(getattr(draft, "citations", ()))
        for link in getattr(draft, "numbers", ()):
            refs.add(getattr(link, "source_ref_id", ""))
    refs.discard("")
    return frozenset(refs)


#: Independently verified membership set from the ratified Book IV Q5
#: fixtures. Every SAFE_AUTHORIZED classification requires membership here.
_RATIFIED_REFERENCE_SURFACE = _load_ratified_reference_surface()


def classify_reference(ref: object) -> ReferenceSafety:
    """Classify a single reference element. Never raises.

    MALFORMED for empty or non-string input. Internal-surface checks run
    first and are never overridden by the authorization namespace.

    A reference is SAFE_AUTHORIZED only when it matches an authorized
    namespace prefix AND is a member of the ratified reference surface
    (Book IV Q5 fixtures). A naming-pattern pass alone is not authorization.
    References that cannot be proven authorized from the ratified surface are
    UNKNOWN_AUTHORIZATION and are omitted from the rendered surface.
    """
    if not isinstance(ref, str):
        return ReferenceSafety.MALFORMED
    value = ref.strip()
    if not value:
        return ReferenceSafety.MALFORMED
    lowered = value.lower()
    upper = value.upper()

    # 1. Internal surface first: never rendered, never authorized.
    if any(upper.startswith(prefix) for prefix in _INTERNAL_PREFIXES):
        return ReferenceSafety.INTERNAL_OR_PROTECTED
    if any(upper.startswith(prefix) for prefix in _INTERNAL_ITEM_PREFIXES):
        return ReferenceSafety.INTERNAL_OR_PROTECTED
    if _UUID_PREFIX.match(value):
        return ReferenceSafety.INTERNAL_OR_PROTECTED
    if any(token in lowered for token in _INTERNAL_TOKENS):
        return ReferenceSafety.INTERNAL_OR_PROTECTED

    # 2. Authorization: membership in the ratified package reference surface.
    #    A naming-pattern pass is not authorization by itself; membership in
    #    the ratified surface is the authoritative basis.
    if any(value.startswith(prefix) for prefix in _AUTHORIZED_PREFIXES):
        if value in _RATIFIED_REFERENCE_SURFACE:
            return ReferenceSafety.SAFE_AUTHORIZED
    if value.startswith(_PROVENANCE_DIGEST_PREFIX):
        if value in _RATIFIED_REFERENCE_SURFACE:
            return ReferenceSafety.SAFE_AUTHORIZED

    return ReferenceSafety.UNKNOWN_AUTHORIZATION


def is_renderable_reference(ref: object) -> bool:
    """True only when a reference is authorized for display."""
    return classify_reference(ref) is ReferenceSafety.SAFE_AUTHORIZED
