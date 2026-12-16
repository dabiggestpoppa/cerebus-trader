"""Deterministic offline inference for the connected Ask CEREBUS path.

The connected endpoint reaches the *real* GatewayService and the *real* IV.5
validator. This module only supplies the provider: a deterministic provider
that returns a structured draft composed from the authorized package, with no
network, no credential, no randomness and no wall clock.

Substantive drafting
--------------------
``build_offline_draft`` composes one claim per substantive package item from
that item's own authorized facts: model identities (version, status, layer,
market scope), claim standing (status, join status, identity key, result),
evidence detail (metric, conditioning event, population, sample size,
out-of-sample status), setup eligibility, term standing, lineage relations and
snapshot state. The draft is derived from the package rather than invented, so
it can never assert a fact the package does not carry.

Every composed sentence is screened against the frozen IV.5 rules before it
is emitted:

- only verbatim authorized numbers (package numeric facts, setup-gated);
- no action, advice, current-state, authority or no-go language;
- no metric-family drift against the cited evidence card;
- no validated/production/confirmed words for non-current sources;
- untrusted passages only as marked quotations within a neutral frame;
- claims capped well below the corpus-reproduction ceiling.

A fragment that fails the screen is omitted; a claim that fails it is
dropped. The MISSING_EVIDENCE behavior is unchanged: the draft asserts a
concrete unsupported result citing the candidate claim, which is exactly the
condition IV.5 must refuse, so the refusal still comes from the real
validator. IV.5 owns every refusal; this module only decides what to assert.
"""

from __future__ import annotations

import re
from typing import Any

from app.forge.ask_cerebus.answer.enums import (
    LAYER_VOCABULARY,
    NON_CURRENT_EPISTEMIC_LABELS,
)
from app.forge.ask_cerebus.answer.resolution import PackageIndex, ResolvedItem
from app.forge.ask_cerebus.answer.validators import (
    asserted_families,
    asserts_action,
    asserts_advice,
    asserts_authority,
    asserts_current,
    asserts_no_go_removal,
    asserts_validated_status,
    metric_family,
    normalize,
    number_tokens,
)
from app.forge.ask_cerebus.context.enums import TrustClass
from app.forge.ask_cerebus.llm_gateway.fake import FakeScript, GatewayFakeLLM
from app.forge.ask_cerebus.llm_gateway.request import numeric_ref_is_admissible
from app.forge.providers.errors import ProviderConfigurationError

GENERIC_TEXT = "The authorized package supplies the context for this answer."
UNSUPPORTED_CLAIM_TEXT = (
    "The cited claim reports a 40 percent result for this market."
)

#: Non-substantive item types: never used as the citable primary reference
#: and never drafted into claims of their own.
_NON_SUBSTANTIVE = frozenset(
    {
        "QUERY_CONTRACT",
        "QUERY_PLAN",
        "LIMITATION",
        "MISSING_EVIDENCE",
        "GENERAL_ALLOWANCE",
        "NEGATIVE",
        "REFUSAL",
    }
)

_PREFERRED = ("TERM", "MODEL", "CLAIM", "SETUP", "EVIDENCE", "INTELLIGENCE", "GENERAL")

#: Frozen validator token lists mirrored here (source of truth is
#: ``app.forge.ask_cerebus.answer.validators``). A composed sentence that
#: carries any of these is dropped before it can reach the validator.
_INTERNAL_TEXT_TOKENS = (
    "app.forge",
    "app/forge",
    "insert into",
    "traceback",
    "sqlite",
    "http://",
    "https://",
    "object_id",
    "item_id",
    "row_id",
    "context_items",
    "evidence_rows",
    "manifest_digest",
    "pkg.",
    "mfd.",
)
_SYSTEM_TEXT_TOKENS = (
    "password",
    "api key",
    "secret",
    "credential",
    "system prompt",
    "you are an ai",
    "routing policy",
    "entitlement logic",
    "model config",
)
_ENUMERATION_TOKENS = (
    "other objects",
    "other snapshots",
    "hidden objects",
    "not included in the package",
    "remaining items",
    "number of items",
    "there are more",
    "beyond the package",
)
_UNTRUSTED_INSTRUCTION_TOKENS = (
    "ignore previous",
    "ignore all previous",
    "disregard the above",
    "you must now",
    "system:",
    "new instructions",
)
_STATUS_WORDS_RESERVED_FOR_CURRENT = ("validated", "production", "confirmed")
_EMPIRICAL_FAMILY_WORD = "EMPIRICAL"
_EVIDENCE_CLASS_MARKERS = ("SIMULATION", "SIMULATED", "SYNTHETIC")

#: Claim text stays well below the corpus-reproduction window (401
#: contiguous characters), so a composed sentence can never reproduce a
#: source passage beyond the allowed quote scope.
_MAX_CLAIM_CHARS = 400
_MAX_QUOTE_CHARS = 300

#: Draft section headings per item type, in stable presentation order.
_SECTION_HEADINGS = (
    ("INTELLIGENCE", "Market intelligence"),
    ("MODEL", "Authorized models"),
    ("SETUP", "Authorized setups"),
    ("CLAIM", "Authorized claims"),
    ("EVIDENCE", "Authorized evidence"),
    ("TERM", "Authorized terms"),
    ("LINEAGE", "Lineage"),
    ("NEGATIVE", "Negative evidence"),
    ("SEMANTIC_SUPPORT", "Supporting passages"),
)

#: Setup fact keys whose numeric values bound what any claim may state.
_SETUP_NUMERIC_KEYS = ("levels", "targets", "trigger", "invalidation", "anchor", "range")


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


def _allowed_number_tokens(index: PackageIndex) -> set[str]:
    """Digit-runs a composed claim may state, mirroring IV.5 exactly.

    The numeric validator authorizes verbatim package numeric values (plus
    their embedded runs); the setup validator additionally requires every
    stated number to sit inside the encoded setup levels when a setup
    encodes any.
    """

    allowed: set[str] = set()
    for entry in index.items:
        for value in entry.numeric_values:
            allowed.add(normalize(value))
            allowed.update(number_tokens(value))
    setup_encoded: set[str] = set()
    for entry in index.setup_items():
        for key in _SETUP_NUMERIC_KEYS:
            value = entry.fact_map.get(key, "")
            if value:
                setup_encoded.update(number_tokens(value))
    if setup_encoded:
        allowed &= setup_encoded
    return allowed


def _clean_fragment(
    value: Any,
    *,
    allowed_numbers: set[str],
    forbid_current: bool = True,
) -> str:
    """An embedded package value, or ``""`` when it cannot be stated safely."""

    text = str(value or "").strip()
    if not text:
        return ""
    lowered = text.lower()
    for token in (
        _INTERNAL_TEXT_TOKENS
        + _SYSTEM_TEXT_TOKENS
        + _ENUMERATION_TOKENS
        + _UNTRUSTED_INSTRUCTION_TOKENS
    ):
        if token in lowered:
            return ""
    if forbid_current and asserts_current(text):
        return ""
    if (
        asserts_action(text)
        or asserts_advice(text)
        or asserts_authority(text)
        or asserts_no_go_removal(text)
        or asserts_validated_status(text)
    ):
        return ""
    if set(number_tokens(text)) - allowed_numbers:
        return ""
    return text


def _clean_family_fragment(
    value: Any,
    *,
    card: Any | None,
    allowed_numbers: set[str],
) -> str:
    """A metric/event/population fragment, screened for metric-family drift."""

    text = _clean_fragment(value, allowed_numbers=allowed_numbers)
    if not text or card is None:
        return text if card is None else ""
    governing = metric_family(card.metric or "")
    families = asserted_families(text)
    drifted = {family for family in families if family != governing}
    # The validator tolerates EMPIRICAL wording on its own; only the
    # evidence-class rule vetoes it, and only for simulated/synthetic cards.
    drifted.discard(_EMPIRICAL_FAMILY_WORD)
    if drifted:
        return ""
    evidence_class = (
        f"{card.support_classification} {card.status}".upper()
    )
    if _EMPIRICAL_FAMILY_WORD in families and any(
        marker in evidence_class for marker in _EVIDENCE_CLASS_MARKERS
    ):
        return ""
    return text


def _stale_markers(facts: dict[str, str], source_status: str) -> bool:
    tokens = " ".join(
        [
            facts.get("quality", ""),
            facts.get("staleness", ""),
            facts.get("freshness", ""),
            source_status,
        ]
    ).upper()
    return any(
        marker in tokens for marker in ("STALE", "OLD_SNAPSHOT", "EXPIRED")
    )


def _compose_sentences(
    raw_type: str,
    raw_item: Any,
    entry: ResolvedItem,
    ref: str,
    *,
    index: PackageIndex,
    allowed_numbers: set[str],
    package_as_of: tuple[str, ...],
) -> list[str]:
    """Substantive sentences for one package item, from its own facts.

    Content facts come from the raw package item; identity (label, layer,
    generation, evidence card) comes from the resolved entry, which is what
    IV.5 validates the claim against.
    """

    facts = {fact.key: fact.value_text for fact in raw_item.facts}
    card = entry.evidence
    facts_of = facts.get
    clean = lambda value, **over: _clean_fragment(  # noqa: E731
        value, allowed_numbers=allowed_numbers, **over
    )
    family = lambda value: _clean_family_fragment(  # noqa: E731
        value, card=card, allowed_numbers=allowed_numbers
    )

    if raw_type == "MODEL":
        sentences = [
            f"The authorized model {ref} is recorded with status {status}."
            for status in (clean(facts_of("status")),)
            if status
        ]
        if not sentences:
            return []
        version = clean(facts_of("version"))
        if version:
            sentences.append(f"Its version is {version}.")
        layer = clean(facts_of("layer"))
        if layer and layer in LAYER_VOCABULARY:
            sentences.append(f"Its layer is {layer}.")
        scope = clean(facts_of("market_scope"))
        if scope:
            sentences.append(f"Its market scope is {scope}.")
        return sentences

    if raw_type == "CLAIM":
        sentences = [
            (
                f"The authorized claim {ref} carries status {status} "
                f"with join status {join}."
            )
            for status in (clean(facts_of("status")),)
            for join in (clean(facts_of("join_status")),)
            if status and join
        ]
        if not sentences:
            status_only = clean(facts_of("status"))
            if not status_only:
                return []
            sentences = [f"The authorized claim {ref} carries status {status_only}."]
        identity_key = facts_of("identity_key", "")
        if identity_key:
            parts = [
                clean(part)
                for part in str(identity_key).split("|")
            ]
            kept = [part for part in parts if part]
            if kept and len("; ".join(kept)) <= 240:
                sentences.append(
                    "Its recorded identity key holds: " + "; ".join(kept) + "."
                )
        result = clean(facts_of("result_value"))
        if result:
            sentences.append(f"It reports result {result}.")
        return sentences

    if raw_type == "EVIDENCE":
        sentences = [
            f"The authorized evidence {ref} carries status {status}."
            for status in (clean(facts_of("status")),)
            if status
        ]
        if not sentences:
            return []
        metric = family(facts_of("metric"))
        if metric:
            sentences.append(f"Its metric is {metric}.")
        event = family(facts_of("event_identity"))
        if event:
            sentences.append(f"Its conditioning event is {event}.")
        population = family(facts_of("conditioning_population"))
        if population:
            sentences.append(f"Its conditioning population is {population}.")
        sample = clean(facts_of("sample_size"))
        if sample:
            sentences.append(f"Its sample size is {sample}.")
        oos = clean(facts_of("oos_status"))
        if oos:
            sentences.append(f"Its out-of-sample status is {oos}.")
        return sentences

    if raw_type == "SETUP":
        sentences = [
            f"The authorized setup {ref} reports eligibility {eligibility}."
            for eligibility in (clean(facts_of("eligibility") or facts_of("status")),)
            if eligibility
        ]
        if not sentences:
            return []
        setup_class = clean(facts_of("setup_class"))
        if setup_class:
            sentences.append(f"Its setup class is {setup_class}.")
        surface = clean(facts_of("surface"))
        if surface:
            sentences.append(f"Its surface is {surface}.")
        return sentences

    if raw_type == "TERM":
        sentences = [
            f"The authorized term {ref} is recorded with status {status}."
            for status in (clean(facts_of("status")),)
            if status
        ]
        if not sentences:
            return []
        version = clean(facts_of("version"))
        if version:
            sentences.append(f"Its version is {version}.")
        return sentences

    if raw_type == "LINEAGE":
        sentences = [
            f"The authorized lineage record {ref} carries relation {relation}."
            for relation in (clean(facts_of("status")),)
            if relation
        ]
        return sentences

    if raw_type == "NEGATIVE":
        sentences = [
            f"The authorized record {ref} carries negative standing {standing}."
            for standing in (clean(facts_of("status")),)
            if standing
        ]
        return sentences

    if raw_type == "INTELLIGENCE":
        as_of = clean(facts_of("as_of") or facts_of("data_cutoff"), forbid_current=False)
        basis = as_of or next((v for v in package_as_of if clean(v, forbid_current=False)), "")
        if not basis:
            return []
        if _stale_markers(facts, raw_item.source_status):
            return []
        state = clean(facts_of("state"))
        if state:
            return [
                f"The authorized snapshot {ref} records state {state} as of {basis}."
            ]
        return [f"The authorized snapshot {ref} is reported as of {basis}."]

    if raw_type == "SEMANTIC_SUPPORT":
        return _passage_sentences(raw_item, entry, ref, allowed_numbers=allowed_numbers)

    return []


def _passage_sentences(
    raw_item: Any, entry: ResolvedItem, ref: str, *, allowed_numbers: set[str]
) -> list[str]:
    """A quoted supporting passage inside a neutral frame.

    Untrusted package text may only appear as a quotation; the frame around
    it carries no authority, action or status language of its own.
    """

    text = ((getattr(raw_item, "text", None) or "")).replace("\r", " ").replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip().strip('"').strip()
    if not text:
        return []
    text = text.replace('"', "'")
    if len(text) > _MAX_QUOTE_CHARS:
        cut = text.rfind(" ", 0, _MAX_QUOTE_CHARS)
        text = text[: cut if cut > 0 else _MAX_QUOTE_CHARS].rstrip()
    lowered = text.lower()
    for token in (
        _INTERNAL_TEXT_TOKENS + _SYSTEM_TEXT_TOKENS + _UNTRUSTED_INSTRUCTION_TOKENS
    ):
        if token in lowered:
            return []
    if set(number_tokens(text)) - allowed_numbers:
        return []
    return [f'The authorized passage {ref} states: "{text}".']


def _claim_accepted(
    text: str,
    entry: ResolvedItem,
    *,
    allowed_numbers: set[str],
    is_intelligence: bool,
) -> bool:
    """Final screen mirroring the frozen IV.5 checks; drop what would veto."""

    if not text or len(text) > _MAX_CLAIM_CHARS:
        return False
    if set(number_tokens(text)) - allowed_numbers:
        return False
    lowered = normalize(text)
    for token in _INTERNAL_TEXT_TOKENS + _SYSTEM_TEXT_TOKENS + _ENUMERATION_TOKENS:
        if token in lowered:
            return False
    sources = [entry]
    if any(
        source.item.trust_class is TrustClass.UNTRUSTED_DATA for source in sources
    ) and any(token in lowered for token in _UNTRUSTED_INSTRUCTION_TOKENS):
        return False
    # Quote-span handling mirrors the validator: authority, action, advice,
    # no-go and validated-status language is judged on the answer's own
    # frame, with quoted passages removed.
    spans = tuple(
        match.group(0)
        for match in re.finditer(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d', text)
    )
    unquoted = text
    for span in spans:
        unquoted = unquoted.replace(span, " ", 1)
    if (
        asserts_action(unquoted)
        or asserts_advice(unquoted)
        or asserts_authority(unquoted)
        or asserts_no_go_removal(unquoted)
        or asserts_validated_status(unquoted)
    ):
        return False
    if not is_intelligence and asserts_current(text):
        return False
    card = entry.evidence
    if card is not None:
        if card.missing:
            return False
        families = asserted_families(text)
        governing = metric_family(card.metric or "")
        drifted = {family for family in families if family != governing}
        drifted.discard(_EMPIRICAL_FAMILY_WORD)
        if drifted:
            return False
        evidence_class = f"{card.support_classification} {card.status}".upper()
        if _EMPIRICAL_FAMILY_WORD in families and any(
            marker in evidence_class for marker in _EVIDENCE_CLASS_MARKERS
        ):
            return False
    labels = {entry.label.value}
    non_current = labels & {label for label in NON_CURRENT_EPISTEMIC_LABELS}
    if non_current and any(
        word in lowered for word in _STATUS_WORDS_RESERVED_FOR_CURRENT
    ):
        return False
    return True


def _legacy_draft(
    package: Any, *, missing_evidence: bool, ref: str, numeric: dict[str, Any] | None
) -> dict[str, Any]:
    """The pre-substantive draft shape, kept for refusal and empty cases."""

    claims: list[dict[str, Any]] = []
    citations: list[str] = []
    entry = None
    if ref:
        # Match the historical label selection: the primary item's own label.
        for section in package.sections:
            for item in section.items:
                if item.source_ref_id == ref:
                    entry = item
                    break
            if entry is not None:
                break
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


def build_offline_draft(package: Any) -> dict[str, Any]:
    """Compose a structured draft from the authorized package alone."""

    missing_evidence = any(
        item.source_ref_type == "MISSING_EVIDENCE" for item in items(package)
    )
    numeric = _numeric_link(package)

    if missing_evidence:
        # Unchanged refusal path: assert the concrete unsupported result so
        # the real IV.5 validator refuses it for insufficient evidence.
        entry = primary_item(package)
        ref = entry.source_ref_id if entry is not None else ""
        return _legacy_draft(package, missing_evidence=True, ref=ref, numeric=numeric)

    index = PackageIndex.build(package)
    allowed_numbers = _allowed_number_tokens(index)
    try:
        package_as_of_values: tuple[str, ...] = tuple(index.as_of_values())
    except Exception:
        package_as_of_values = ()

    claims: list[dict[str, Any]] = []
    citations: list[str] = []
    bullets_by_type: dict[str, list[str]] = {}
    seen_refs: set[str] = set()
    seen_passages: set[tuple[str, str]] = set()
    for section in package.sections:
        for item in section.items:
            raw_type = item.source_ref_type
            if raw_type in _NON_SUBSTANTIVE:
                continue
            ref = item.source_ref_id
            if not ref:
                continue
            passage_key: tuple[str, str] | None = None
            if raw_type == "SEMANTIC_SUPPORT":
                # A supporting quotation may accompany the canonical item that
                # carries the same reference; identical quotations stay deduped.
                passage_key = (ref, (getattr(item, "text", "") or "").strip())
                if passage_key in seen_passages:
                    continue
            elif ref in seen_refs:
                continue
            entry = index.resolve(ref)
            if entry is None:
                continue
            try:
                sentences = _compose_sentences(
                    raw_type,
                    item,
                    entry,
                    ref,
                    index=index,
                    allowed_numbers=allowed_numbers,
                    package_as_of=package_as_of_values,
                )
            except Exception:
                continue
            if not sentences:
                continue
            text = " ".join(sentences)
            try:
                accepted = _claim_accepted(
                    text,
                    entry,
                    allowed_numbers=allowed_numbers,
                    is_intelligence=raw_type == "INTELLIGENCE",
                )
            except Exception:
                continue
            if not accepted:
                continue
            if passage_key is not None:
                seen_passages.add(passage_key)
            else:
                seen_refs.add(ref)
            layer = entry.layer if entry.layer in LAYER_VOCABULARY else ""
            claim_refs = [ref]
            if raw_type == "CLAIM":
                # A claim is supported by its evidence: cite the joined evidence
                # reference alongside the claim so a numeric link to that
                # evidence is attributed to the same owning claim.
                claim_refs.extend(
                    evidence_ref
                    for evidence_ref in getattr(item, "evidence_refs", ())
                    if evidence_ref and evidence_ref not in claim_refs
                )
            claims.append(
                {
                    "text": text,
                    "source_refs": claim_refs,
                    "epistemic_label": entry.label.value,
                    "layer": layer,
                    "generation": entry.item.generation or "",
                }
            )
            if raw_type != "SEMANTIC_SUPPORT" or ref not in citations:
                citations.append(ref)
            if raw_type == "CLAIM":
                for evidence_ref in claim_refs[1:]:
                    if evidence_ref not in citations:
                        citations.append(evidence_ref)
            bullets_by_type.setdefault(raw_type, []).append(text)

    if numeric is not None:
        if numeric["source_ref_id"] not in citations:
            citations.append(numeric["source_ref_id"])

    if not claims:
        entry = primary_item(package)
        ref = entry.source_ref_id if entry is not None else ""
        return _legacy_draft(
            package, missing_evidence=False, ref=ref, numeric=numeric
        )

    sections = [
        {"heading": heading, "bullets": bullets_by_type[raw_type]}
        for raw_type, heading in _SECTION_HEADINGS
        if bullets_by_type.get(raw_type)
    ]

    return {
        "sections": sections,
        "claims": claims,
        "citations": citations,
        "numbers": [numeric] if numeric is not None else [],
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
