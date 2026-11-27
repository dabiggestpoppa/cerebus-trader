"""Deterministic UI components for the Book V interface.

All functions are pure: they take presentation model data
(:class:`BookVInterfaceResponse` or its elements) and return HTML strings.
No network calls, no route access, no provider integration, no state
mutation. Components are deterministic functions of the presentation
model produced by :class:`PresentationAdapter`.

Security boundaries:

* All user-provided text is HTML-escaped before rendering.
* No internal evidence identifiers (row ids, manifest digests, object ids)
  are rendered.
* No raw :class:`GatewayDraft` provider output is accepted.
* No provider, model, latency, cost, or prompt internals are rendered.
* Refusals never render as successful answers.
* Empty ``limitations`` tuples remain valid (never synthesized).
"""

from __future__ import annotations

from typing import Any

from app.forge.book_v.presentation.citation_policy import CitationAuthorization
from app.forge.book_v.presentation.model import (
    BookVCitation,
    BookVClaim,
    BookVInterfaceResponse,
    BookVNumber,
    BookVSection,
)

#: Validated answer depths per IV.5 ``AnswerDepth``.
VALID_DEPTHS = frozenset({"BEGINNER", "OPERATOR", "RESEARCHER"})

#: Valid setup eligibility verdicts per IV.5 ``SetupVerdict``.
VALID_VERDICTS = frozenset({"ELIGIBLE", "WATCH", "UNRESOLVED", "BLOCKED"})


def _escape(text: str) -> str:
    """Escape HTML special characters in user-provided text."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#x27;")
    )


def _attr(name: str, value: str) -> str:
    """Render a single HTML attribute with an escaped value."""
    return f'{name}="{_escape(value)}"'


def render_depth_badge(depth: str) -> str:
    """Render a depth badge (BEGINNER/OPERATOR/RESEARCHER).

    Implements BV-F1-06: display answer depth. The depth label is
    preserved verbatim from the presentation model; no semantic
    reinterpretation is performed.
    """
    if depth not in VALID_DEPTHS:
        raise ValueError(f"Invalid answer depth: {depth!r}")
    return (
        f'<span class="depth-badge depth-{depth.lower()}" '
        f'{_attr("aria-label", f"Depth: {depth}")} '
        f'aria-hidden="true">{_escape(depth)}</span>'
    )


def _authorization(
    citation: BookVCitation, answer_id: str | None = None
) -> CitationAuthorization | None:
    """Return the citation's authorization proof, or None when it is invalid.

    A ``BookVCitation`` is publicly constructible, so the instance alone is
    never treated as proof. The renderer requires a minted
    :class:`CitationAuthorization` that agrees with the citation it is
    attached to on every displayed field: enclosing response, source identity,
    source type, source status, generation and the exact nested arrays.

    ``answer_id`` is the enclosing response's identity. When supplied -- as it
    always is on the real rendering path -- a token minted for another response
    is refused, so authority cannot be transplanted between answers. When a
    displayed field was mutated after projection, the agreement check fails and
    the citation renders as unavailable rather than disclosing the mutation.
    """
    authorization = citation.authorization
    if not isinstance(authorization, CitationAuthorization):
        return None
    if not authorization.answer_id:
        return None
    if answer_id is not None and authorization.answer_id != answer_id:
        return None
    if authorization.source_ref_id != citation.source_ref_id:
        return None
    if authorization.source_ref_type != citation.source_ref_type:
        return None
    if authorization.source_status != citation.source_status:
        return None
    if authorization.generation != citation.generation:
        return None
    if authorization.provenance_refs != tuple(citation.provenance_refs):
        return None
    if authorization.evidence_refs != tuple(citation.evidence_refs):
        return None
    if authorization.supporting_evidence_refs != tuple(
        citation.supporting_evidence_refs
    ):
        return None
    return authorization


def _render_unavailable_citation(depth: str) -> str:
    """Render the safe, truthful state for an unauthorized citation.

    No reference, type, status, generation or nested provenance is emitted:
    an unproven citation must not disclose the identity it claims. The depth
    class is preserved so the OPTION B layout is unchanged.
    """
    return (
        f'<div class="citation citation-unavailable '
        f'citation-depth-{depth.lower()}" data-ref-id="" '
        f'{_attr("aria-label", "Citation unavailable")} role="note">'
        f'<span class="citation-unavailable">'
        f"Citation unavailable: no per-response authorization</span></div>"
    )


def render_citation(
    citation: BookVCitation,
    depth: str = "BEGINNER",
    answer_id: str | None = None,
) -> str:
    """Render a single citation with depth-aware safe provenance fields.

    Implements BV-F1-04: preserve model generation in citations. The
    ``source_ref_id`` is an authorized package reference, never an
    internal row or object id. All fields are escaped before rendering.

    Trust boundary (BA-44): a citation is rendered only when it carries a
    valid per-response authorization minted by the presentation adapter.
    A directly constructed citation -- including one carrying an internal
    ``source_ref_id`` -- renders as unavailable instead.

    Depth behavior (OPTION B, preserved):
      BEGINNER: source_ref_id + generation
      OPERATOR: + source_ref_type + source_status
      RESEARCHER: + provenance_refs + evidence_refs

    At RESEARCHER depth, authorized nested references are rendered per
    element from the citation's authorization, together with the supporting
    evidence IV.5 validated (which may not be separately cited) and a truthful
    completeness indicator. When elements had to be omitted because they could
    not be proven to belong to this response, an "expanded provenance
    incomplete" state is rendered in place of inventing or guessing provenance.

    ``answer_id`` binds the render to the enclosing response. The real path
    (:func:`render_validated_answer`) always supplies it, so a citation
    authorization minted for one answer never renders inside another.
    """
    if depth not in VALID_DEPTHS:
        raise ValueError(f"Invalid answer depth: {depth!r}")
    if not isinstance(citation, BookVCitation):
        raise ValueError(
            "Book V UI rendering accepts only BookVCitation; "
            f"got {type(citation).__name__!r}"
        )
    authorization = _authorization(citation, answer_id)
    if authorization is None:
        return _render_unavailable_citation(depth)

    parts = [
        f'<span class="citation-ref-id">{_escape(citation.source_ref_id)}</span>'
    ]
    if depth in ("OPERATOR", "RESEARCHER"):
        parts.append(
            f'<span class="citation-type">{_escape(citation.source_ref_type)}</span>'
        )
        parts.append(
            f'<span class="citation-status">{_escape(citation.source_status)}</span>'
        )
    parts.append(f'<span class="citation-generation">{_escape(citation.generation)}</span>')
    if depth == "RESEARCHER":
        if authorization.provenance_refs:
            prov = "".join(
                f'<span class="provenance-ref">{_escape(r)}</span>'
                for r in authorization.provenance_refs
            )
            parts.append(f'<span class="citation-provenance-refs">{prov}</span>')
        if authorization.evidence_refs:
            ev = "".join(
                f'<span class="evidence-ref">{_escape(r)}</span>'
                for r in authorization.evidence_refs
            )
            parts.append(f'<span class="citation-evidence-refs">{ev}</span>')
        if authorization.supporting_evidence_refs:
            support = "".join(
                f'<span class="supporting-evidence-ref">{_escape(r)}</span>'
                for r in authorization.supporting_evidence_refs
            )
            parts.append(
                f'<span class="citation-supporting-evidence">{support}</span>'
            )
        status = authorization.provenance_status
        if status == "COMPLETE":
            parts.append(
                '<span class="citation-provenance-complete">'
                "expanded provenance verified</span>"
            )
        elif status == "UNAVAILABLE":
            parts.append(
                '<span class="citation-provenance-unavailable">'
                "no expanded provenance available</span>"
            )
        elif status == "INCOMPLETE" or authorization.nested_omitted:
            parts.append(
                '<span class="citation-provenance-incomplete">'
                "expanded provenance incomplete</span>"
            )
    return (
        f'<div class="citation citation-depth-{depth.lower()}" '
        f'{_attr("data-ref-id", citation.source_ref_id)}>'
        f'{"".join(parts)}</div>'
    )


def render_citations(
    citations: tuple[BookVCitation, ...],
    depth: str = "BEGINNER",
    answer_id: str | None = None,
) -> str:
    """Render all citations as a bounded, attributed list.

    Depth is passed through to each citation renderer so the correct
    field set is shown per citation depth. ``answer_id`` is the enclosing
    response identity and is forwarded so each citation is bound to it.
    """
    if depth not in VALID_DEPTHS:
        raise ValueError(f"Invalid answer depth: {depth!r}")
    if not citations:
        return '<div class="citations" aria-label="No citations"></div>'
    items = "".join(
        render_citation(c, depth=depth, answer_id=answer_id) for c in citations
    )
    return f'<div class="citations">{items}</div>'


def render_numbers(numbers: tuple[BookVNumber, ...]) -> str:
    """Render numeric values that resolve to authorized package evidence.

    Implements BV-F1-08: refuse unsupported statistics. Numbers are only
    rendered when they appear in the presentation model (i.e. they have
    already been validated by IV.5). No number is invented or
    recalculated here.
    """
    if not numbers:
        return '<div class="numbers" aria-label="No numbers"></div>'
    items = "".join(
        f'<div class="number">'
        f'<span class="number-value">{_escape(n.value_text)}</span>'
        f'<span class="number-unit">{_escape(n.unit)}</span>'
        f'<span class="number-source">{_escape(n.source_ref_id)}</span>'
        f"</div>"
        for n in numbers
    )
    return f'<div class="numbers">{items}</div>'


def render_claim(claim: BookVClaim) -> str:
    """Render a single claim preserving epistemic status and generation.

    Implements BV-F1-01 and BV-F1-05: render claims and preserve
    epistemic labels. The label is copied verbatim from the presentation
    model; it is never upgraded or reinterpreted.
    """
    return (
        f'<div class="claim" {_attr("data-claim-id", claim.claim_id)} '
        f'{_attr("aria-label", f"Claim {claim.claim_id}")}>'
        f'<span class="claim-epistemic-label">{_escape(claim.epistemic_label)}</span>'
        f'<span class="claim-layer">{_escape(claim.layer)}</span>'
        f'<span class="claim-generation">{_escape(claim.generation)}</span>'
        f'<span class="claim-text">{_escape(claim.text)}</span>'
        f"</div>"
    )


def render_section(section: BookVSection) -> str:
    """Render a single answer section preserving ratified depth order.

    Implements BV-F1-01 and BV-F2-03: render sections and preserve
    section order. Sections are rendered in the order supplied by the
    presentation model, which reflects IV.5 ``SECTION_ORDER`` for the
    answer depth.
    """
    bullets = "".join(f"<li>{_escape(b)}</li>" for b in section.bullets)
    return (
        f'<section class="answer-section" '
        f'{_attr("data-section-id", section.section_id)} '
        f'{_attr("aria-label", f"Section {section.heading}")}>'
        f"<h3>{_escape(section.heading)}</h3>"
        f"<ul>{bullets}</ul>"
        f"</section>"
    )


def render_answer_sections(
    sections: tuple[BookVSection, ...],
) -> str:
    """Render answer sections in ratified depth order.

    Implements BV-F2-03: depth-aware answer layout. Sections preserve
    their IV.5 ``SECTION_ORDER`` for the answer depth; no section is
    dropped, added, or reordered.
    """
    if not sections:
        return '<div class="sections" aria-label="No sections"></div>'
    items = "".join(render_section(s) for s in sections)
    return f'<div class="sections">{items}</div>'


def render_limitations(limitations: tuple[str, ...]) -> str:
    """Render inherited context limitations.

    Implements BV-F1-09: preserve limitations as inherited restrictions.
    An empty tuple is legal and is rendered as "(no inherited
    limitations)" — it is never treated as evidence that a refusal has
    no reason, and no limitation is synthesized.
    """
    if not limitations:
        return (
            '<div class="limitations empty" aria-label="No inherited limitations">'
            "<span>(no inherited limitations)</span></div>"
        )
    items = "".join(f"<li>{_escape(l)}</li>" for l in limitations)
    return f'<div class="limitations"><ul>{items}</ul></div>'


def render_eligibility(verdict: str) -> str:
    """Render setup eligibility verdict.

    Implements BV-F1-07: display setup eligibility verdict. The verdict
    is preserved verbatim from the presentation model; no eligibility
    change is performed here.
    """
    if verdict not in VALID_VERDICTS:
        raise ValueError(f"Invalid setup verdict: {verdict!r}")
    return (
        f'<span class="eligibility verdict-{verdict.lower()}" '
        f'{_attr("aria-label", f"Setup eligibility: {verdict}")} '
        f'aria-hidden="true">{_escape(verdict)}</span>'
    )


def render_refusal(
    code: str,
    detail: str,
    findings: tuple[str, ...],
    limitations: tuple[str, ...],
) -> str:
    """Render a governed refusal per F-07a Option C.

    Implements BV-F1-02 and BV-F2-01: render refusal code/detail/findings
    per Option C. ``code`` is the primary refusal reason; ``findings`` are
    supporting validation findings; ``detail`` is consumer-safe
    explanatory prose; ``limitations`` are inherited context restrictions
    shown alongside, never merged into the reason. An empty ``limitations``
    tuple is legal and never suppresses the refusal.
    """
    findings_html = "".join(f"<li>{_escape(f)}</li>" for f in findings)
    if limitations:
        limitations_html = "".join(f"<li>{_escape(l)}</li>" for l in limitations)
    else:
        limitations_html = '<li class="none">(no inherited limitations)</li>'
    return (
        f'<div class="refusal" {_attr("data-refusal-code", code)} '
        f'{_attr("aria-label", f"Refusal: {code}")} '
        f'role="alert" aria-live="polite">'
        f'<div class="refusal-code">{_escape(code)}</div>'
        f'<div class="refusal-detail">{_escape(detail)}</div>'
        f'<div class="refusal-findings"><ul>{findings_html}</ul></div>'
        f'<div class="refusal-limitations"><ul>{limitations_html}</ul></div>'
        f"</div>"
    )


def render_validated_answer(response: BookVInterfaceResponse) -> str:
    """Render a validated answer as HTML.

    Implements BV-F1-01 through BV-F1-10: render sections, claims,
    citations, answer_id, depth, model generation, epistemic labels,
    setup eligibility, limitations, and refusal of unsupported
    statistics. No number is rendered unless it resolves to authorized
    package evidence.
    """
    sections_html = render_answer_sections(response.sections)
    claims_html = "".join(render_claim(c) for c in response.claims)
    citations_html = render_citations(
        response.citations, depth=response.depth, answer_id=response.answer_id
    )
    numbers_html = render_numbers(response.numbers)
    limitations_html = render_limitations(response.limitations)
    depth_html = render_depth_badge(response.depth)
    return (
        f'<div class="validated-answer" '
        f'{_attr("data-outcome", "VALIDATED_ANSWER")} '
        f'{_attr("data-answer-id", response.answer_id)} '
        f'{_attr("aria-label", "Validated answer")} '
        f'aria-live="polite">'
        f'{depth_html}'
        f'{sections_html}'
        f'<div class="claims">{claims_html}</div>'
        f'{citations_html}'
        f'{numbers_html}'
        f'{limitations_html}'
        f"</div>"
    )


def render_governed_refusal(response: BookVInterfaceResponse) -> str:
    """Render a governed refusal as HTML.

    Implements BV-F1-02 and BV-F2-01: render refusal code/detail/findings
    per F-07a Option C. A refusal never renders as a successful answer:
    no sections, claims, citations, or numbers are rendered.
    """
    depth_html = render_depth_badge(response.depth)
    refusal_html = render_refusal(
        response.code, response.detail, response.findings, response.limitations
    )
    return (
        f'<div class="governed-refusal" '
        f'{_attr("data-outcome", "GOVERNED_REFUSAL")} '
        f'{_attr("data-answer-id", response.answer_id)} '
        f'{_attr("aria-label", "Governed refusal")} '
        f'role="alert" aria-live="polite">'
        f'{depth_html}'
        f'{refusal_html}'
        f"</div>"
    )


def render_interface_response(response: BookVInterfaceResponse) -> str:
    """Main renderer - dispatches based on outcome.

    Accepts only :class:`BookVInterfaceResponse` (produced by the
    presentation adapter). Raises :class:`ValueError` for any input that
    is not a :class:`BookVInterfaceResponse` or for any outcome other
    than ``VALIDATED_ANSWER`` or ``GOVERNED_REFUSAL``.
    """
    if not isinstance(response, BookVInterfaceResponse):
        raise ValueError(
            "Book V UI rendering accepts only BookVInterfaceResponse; "
            f"got {type(response).__name__!r}"
        )
    if response.is_answer():
        return render_validated_answer(response)
    if response.is_refusal():
        return render_governed_refusal(response)
    raise ValueError(f"Unknown interface response outcome: {response.outcome!r}")


__all__ = [
    "VALID_DEPTHS",
    "VALID_VERDICTS",
    "render_answer_sections",
    "render_citation",
    "render_citations",
    "render_claim",
    "render_eligibility",
    "render_governed_refusal",
    "render_interface_response",
    "render_limitations",
    "render_numbers",
    "render_refusal",
    "render_section",
    "render_validated_answer",
]
