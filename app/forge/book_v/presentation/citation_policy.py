"""Book V per-response citation reference authorization policy (V2).

Governs which reference elements may reach the Book V rendering surface. A
reference is displayable only when its safety AND its authorization are
established for *this response*. A naming-pattern pass, a digest format, or
membership in an offline test-fixture corpus is not authorization (BA-44).

Authorization basis (V2)
-----------------------

Authorization is derived from the specific validated answer under
presentation (:func:`answer_reference_surface`): the identity surface the
IV.5 answer itself declares -- its citations, claim ``source_refs``, number
``source_ref_id`` values and the validated record's ``cited_refs``. A nested
``provenance_refs`` / ``evidence_refs`` element is authorized only when

1. it is syntactically safe,
2. it is not an internal identity,
3. it is associated with this response: it is one of the response's own
   declared identities, or it is the provenance content digest of *the
   citation it is attached to*,
4. the citation it belongs to is itself an authorized primary reference, and
5. the citation's generation agrees with every generation the response
   declares for that identity (no cross-generation promotion).

Nothing else authorizes a reference. A reference belonging to another
response (or to an unrelated fixture scenario) is not authorized here even
when it is well formed and appears elsewhere in the corpus.

This policy is Book V-owned and imports no test fixtures. Q5 fixtures remain
test/evaluation material only; the offline evaluation context constructs its
own explicit surface (:mod:`app.forge.ask_cerebus.evaluation.citation_surface`).

It does not read, modify, or weaken IV.5 ``is_internal_ref()`` or
``CITATION_OUTSIDE_PACKAGE``; its internal-surface coverage is a superset of
the IV.5 surface, because it additionally rejects the ``claim_id`` and
``evidence_id`` internal tokens that IV.5 does not list.

Classifications
---------------

* ``SAFE_AUTHORIZED`` - safe and authorized for this response; renderable.
* ``INTERNAL_OR_PROTECTED`` - internal token, path, alias, or UUID; never
  rendered.
* ``UNKNOWN_AUTHORIZATION`` - well formed but not authorized for this
  response; omitted from the rendered surface (incomplete provenance).
* ``MALFORMED`` - empty or non-string; omitted.

Without an explicit authorization surface every classification is
``UNKNOWN_AUTHORIZATION`` (fail closed).

Policy version: ``BOOK_V_CITATION_REFERENCE_POLICY_V2``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

__all__ = [
    "BOOK_V_CITATION_REFERENCE_POLICY_V2",
    "CITATION_REFERENCE_POLICY_V1_SUPERSEDED",
    "CitationAuthorization",
    "CitationAuthorizationDecision",
    "ReferenceSafety",
    "ReferenceSurface",
    "answer_reference_surface",
    "authorize_citation",
    "classify_nested_reference",
    "classify_reference",
    "is_renderable_reference",
    "provenance_digest",
    "reference_surface",
]

BOOK_V_CITATION_REFERENCE_POLICY_V2 = "BOOK_V_CITATION_REFERENCE_POLICY_V2"

#: The superseded BA-43 policy, which authorized a reference from membership
#: in the global frozen Q5 fixture set. Recorded for lineage only; it is not
#: used by any runtime or evaluation path after BA-44.
CITATION_REFERENCE_POLICY_V1_SUPERSEDED = "BOOK_V_CITATION_REFERENCE_POLICY_V1"

#: Ratified package reference namespace. A reference must be in this
#: namespace (or be a provenance content digest) to be considered at all;
#: the namespace is a format rule, never authorization on its own.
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
    "PV.",        # provenance-vector references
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
_UUID_PREFIX = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-", re.IGNORECASE
)


class ReferenceSafety(str, Enum):
    """Authorization/safety classification of a single reference element."""

    SAFE_AUTHORIZED = "safe_authorized"
    INTERNAL_OR_PROTECTED = "internal_or_protected"
    UNKNOWN_AUTHORIZATION = "unknown_authorization"
    MALFORMED = "malformed"


def provenance_digest(identity: str) -> str:
    """Provenance content digest for a package identity.

    The ratified package builder records ``sha256:<hex>`` of the item's own
    ``source_ref_id`` as its provenance reference. This is a content binding,
    not an object identifier.
    """
    return _PROVENANCE_DIGEST_PREFIX + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _looks_like_reference(value: str) -> bool:
    """True when a string matches the ratified reference namespace format."""
    if value.startswith(_PROVENANCE_DIGEST_PREFIX):
        return True
    return any(value.startswith(prefix) for prefix in _AUTHORIZED_PREFIXES)


@dataclass(frozen=True)
class ReferenceSurface:
    """The authorization surface of exactly one response (or evaluation set).

    ``identities`` are the reference identities the validated answer declares
    for itself. ``provenance_digests`` binds each identity to its provenance
    content digest, so a nested provenance reference can be proven to belong
    to a specific source. ``generations`` records, per identity, the
    generation(s) the response declares for it.

    A surface is data, not a capability: it never grants authority to a
    reference it does not list, and it carries the answer id it was built
    from so a minted citation authorization can be bound to that response.
    """

    answer_id: str
    label: str
    identities: frozenset[str]
    provenance_digests: frozenset[tuple[str, str]] = frozenset()
    generations: tuple[tuple[str, frozenset[str]], ...] = ()

    def authorizes_identity(self, ref: object) -> bool:
        """True only when ``ref`` is one of this response's declared identities."""
        if not isinstance(ref, str):
            return False
        value = ref.strip()
        return bool(value) and value in self.identities

    def authorizes_primary(self, ref: object) -> bool:
        """A primary reference is authorized when it is a declared identity.

        A provenance digest is not a primary identity: digests describe
        content of a declared source and never authorize a citation slot.
        """
        return self.authorizes_identity(ref)

    def authorizes_nested(self, ref: object, *, citation_source_ref_id: str) -> bool:
        """A nested reference is authorized for one citation only.

        It must be either a declared identity of this response or the
        provenance digest of the citation it is attached to. Odd base types,
        empty values and unrelated digests are refused.
        """
        if not isinstance(ref, str):
            return False
        value = ref.strip()
        if not value:
            return False
        if value in self.identities:
            return True
        return (citation_source_ref_id, value) in self.provenance_digests

    def declared_generations(self, identity: str) -> frozenset[str]:
        """Generations this response declares for ``identity`` (may be empty)."""
        for ref, generations in self.generations:
            if ref == identity:
                return generations
        return frozenset()


def reference_surface(
    refs: Any, *, label: str, answer_id: str = ""
) -> ReferenceSurface:
    """Build a surface from an explicit, caller-owned set of identities.

    Used by evaluation contexts that authorize a declared corpus explicitly.
    Production presentation builds its surface from the validated answer with
    :func:`answer_reference_surface`; it never passes a fixture corpus here.
    """
    identities = {
        value.strip()
        for value in refs
        if isinstance(value, str) and value.strip()
    }
    return ReferenceSurface(
        answer_id=answer_id,
        label=label,
        identities=frozenset(identities),
        provenance_digests=frozenset(
            (identity, provenance_digest(identity)) for identity in identities
        ),
    )


def answer_reference_surface(answer: Any) -> ReferenceSurface:
    """Derive the per-response authorization surface from an IV.5 DTO.

    Only the validated answer's own declared material is read: citations,
    claim ``source_refs``, number ``source_ref_id`` values and the record's
    ``cited_refs``. No fixture corpus, no global allowedlist, no network, no
    hidden context. Any other object yields an empty surface (fail closed).
    """
    if answer is None:
        return ReferenceSurface(answer_id="", label="EMPTY", identities=frozenset())

    identities: set[str] = set()
    generations: dict[str, set[str]] = {}

    for claim in getattr(answer, "claims", ()) or ():
        refs = tuple(getattr(claim, "source_refs", ()) or ())
        generation = getattr(claim, "generation", "") or ""
        for ref in refs:
            identities.add(ref)
            if generation:
                generations.setdefault(ref, set()).add(generation)
    for number in getattr(answer, "numbers", ()) or ():
        identities.add(getattr(number, "source_ref_id", "") or "")
    for citation in getattr(answer, "citations", ()) or ():
        identities.add(getattr(citation, "source_ref_id", "") or "")
    record = getattr(answer, "record", None)
    if record is not None:
        identities.update(getattr(record, "cited_refs", ()) or ())
    identities.discard("")

    answer_id = getattr(answer, "answer_id", "") or ""
    return ReferenceSurface(
        answer_id=answer_id,
        label=f"ANSWER:{answer_id}" if answer_id else "ANSWER",
        identities=frozenset(identities),
        provenance_digests=frozenset(
            (identity, provenance_digest(identity)) for identity in identities
        ),
        generations=tuple(
            (ref, frozenset(values)) for ref, values in sorted(generations.items())
        ),
    )


_SEAL = object()


@dataclass(frozen=True)
class CitationAuthorization:
    """Proof that one citation was authorized against one response surface.

    Instances are minted only by :func:`authorize_citation`. The private seal
    makes a publicly constructed instance invalid, so a caller cannot turn a
    hand-built ``BookVCitation`` into an authorized citation by supplying the
    remaining fields. (Python cannot create a true capability boundary inside
    one process; this is the enforceable construction barrier for the
    rendering path, and the renderer additionally re-checks every field.)
    """

    answer_id: str
    source_ref_id: str
    generation: str
    authorized_nested: frozenset[str]
    nested_omitted: bool
    _seal: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise ValueError(
                "CitationAuthorization must be minted by "
                "authorize_citation(); construction does not prove authorization"
            )


@dataclass(frozen=True)
class CitationAuthorizationDecision:
    """Outcome of authorizing one citation for one response."""

    authorized: bool
    provenance_refs: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    nested_omitted: bool = False
    authorization: CitationAuthorization | None = None
    reason: str = ""


def authorize_citation(
    citation: Any, surface: ReferenceSurface | None
) -> CitationAuthorizationDecision:
    """Authorize one citation against one response surface. Never raises.

    The primary reference must be a declared identity of the response, keep
    its own generation, and be syntactically safe. Nested provenance and
    evidence references are then filtered element by element; elements that
    cannot be proven to belong to this response and this source are omitted
    (the visible record of incomplete provenance) rather than displayed.
    """
    if surface is None:
        return CitationAuthorizationDecision(
            authorized=False, reason="no_authorization_surface"
        )
    if not isinstance(citation, object) or citation is None:
        return CitationAuthorizationDecision(
            authorized=False, reason="malformed_citation"
        )
    source_ref_id = getattr(citation, "source_ref_id", "")
    generation = getattr(citation, "generation", "") or ""
    if classify_reference(source_ref_id, surface) is not ReferenceSafety.SAFE_AUTHORIZED:
        return CitationAuthorizationDecision(
            authorized=False, reason="primary_not_authorized"
        )
    declared = surface.declared_generations(source_ref_id)
    if declared and generation not in declared:
        return CitationAuthorizationDecision(
            authorized=False, reason="generation_not_authorized"
        )

    provenance_in = tuple(getattr(citation, "provenance_refs", ()) or ())
    evidence_in = tuple(getattr(citation, "evidence_refs", ()) or ())
    provenance_refs = tuple(
        ref
        for ref in provenance_in
        if classify_nested_reference(
            ref, surface, citation_source_ref_id=source_ref_id
        )
        is ReferenceSafety.SAFE_AUTHORIZED
    )
    evidence_refs = tuple(
        ref
        for ref in evidence_in
        if classify_nested_reference(
            ref, surface, citation_source_ref_id=source_ref_id
        )
        is ReferenceSafety.SAFE_AUTHORIZED
    )
    nested_omitted = (
        len(provenance_refs) != len(provenance_in)
        or len(evidence_refs) != len(evidence_in)
    )
    authorization = CitationAuthorization(
        answer_id=surface.answer_id,
        source_ref_id=source_ref_id,
        generation=generation,
        authorized_nested=frozenset(provenance_refs + evidence_refs),
        nested_omitted=nested_omitted,
        _seal=_SEAL,
    )
    return CitationAuthorizationDecision(
        authorized=True,
        provenance_refs=provenance_refs,
        evidence_refs=evidence_refs,
        nested_omitted=nested_omitted,
        authorization=authorization,
        reason="authorized_for_response",
    )


def classify_reference(
    ref: object, surface: ReferenceSurface | None = None
) -> ReferenceSafety:
    """Classify a single reference element against a response surface.

    Never raises. MALFORMED for empty or non-string input. Internal-surface
    checks run first and are never overridden by the authorization surface.
    Without a surface, a well-formed reference is ``UNKNOWN_AUTHORIZATION``.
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

    # 2. Format gate: the naming convention is not authorization.
    if not _looks_like_reference(value):
        return ReferenceSafety.UNKNOWN_AUTHORIZATION

    # 3. Authorization: membership in this response's declared identity set.
    if surface is not None and surface.authorizes_primary(value):
        return ReferenceSafety.SAFE_AUTHORIZED
    return ReferenceSafety.UNKNOWN_AUTHORIZATION


def classify_nested_reference(
    ref: object,
    surface: ReferenceSurface | None,
    *,
    citation_source_ref_id: str,
) -> ReferenceSafety:
    """Classify a nested element (provenance/evidence) for one citation.

    Nested elements additionally admit the provenance content digest of the
    citation they are attached to: that digest is a content binding to a
    declared source, never a primary citation identity, which is why
    :func:`classify_reference` does not accept it for a citation slot.
    """
    safety = classify_reference(ref, surface)
    if safety is ReferenceSafety.UNKNOWN_AUTHORIZATION and isinstance(ref, str):
        value = ref.strip()
        if surface is not None and surface.authorizes_nested(
            value, citation_source_ref_id=citation_source_ref_id
        ):
            return ReferenceSafety.SAFE_AUTHORIZED
    return safety


def is_renderable_reference(
    ref: object, surface: ReferenceSurface | None = None
) -> bool:
    """True only when a reference is authorized for this response."""
    return classify_reference(ref, surface) is ReferenceSafety.SAFE_AUTHORIZED
