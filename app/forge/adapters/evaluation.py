"""Book IV controlled OpenRouter evaluation engine (BA-49 R3).

One runner serves offline (MockTransport), operator-authorized controlled-live
(real HTTPS) and test compositions. It traverses the real governed path:

    synthetic authorized context
      -> GatewayService (Book IV.4, frozen)
      -> OpenRouterAdapter (Book IV transport)
      -> HTTP transport (httpx.MockTransport offline, real client live)
      -> GatewayDraft validation (IV.4 draft guard)
      -> IV.5 validate_answer
      -> Book V presentation (verified)

A real monotonic clock is injected into the gateway for measured attempt
latency, remaining deadline and total evaluation duration. Spending exposure is
reserved before each actual attempt through the Book IV ``SpendingLedger`` (the
frozen gateway accounting contract is not modified).

R3 corrections:

* Genuine inference cases (``GEN-*``) are separated from adversarial response
  injection controls (``ADV-*``). Adversarial controls are offline-only and
  never travel on a real transport.
* The conservative per-attempt reserve is derived from a validated pricing
  schedule and bounded token counts, never an arbitrary constant.
* Real execution requires a spending ledger; unknown billing or a reserve
  overrun halts every subsequent outbound attempt.
* ``GEN-02`` is a genuinely supported numerical case that reaches a current
  ``ValidatedAnswer`` through IV.5.

No protected corpus material is used: every package is a frozen synthetic
fixture, and receipts never contain prompts, credentials or provider bodies.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping

import httpx

from app.forge.adapters.openrouter import (
    DEFAULT_API_ENDPOINT,
    PROMPT_TOKEN_BOUND,
    AttemptPricing,
    OpenRouterConfig,
    SpendingLedger,
    build_openrouter_adapter,
    serialized_prompt_bound,
)
from app.forge.ask_cerebus.answer.schema import ValidatedAnswer
from app.forge.ask_cerebus.answer.service import validate_answer
from app.forge.ask_cerebus.context.enums import (
    ContextOutcome,
    ContextSectionId,
    EpistemicLabel,
    TrustClass,
)
from app.forge.ask_cerebus.context.schema import (
    AuthorizedContextManifest,
    AuthorizedContextPackage,
    ContextFact,
    ContextItem,
    ContextSection,
)
from app.forge.ask_cerebus.context.versions import (
    CONTEXT_CONTRACT_V1,
    CONTEXT_MANIFEST_V1,
)
from app.forge.ask_cerebus.interpreter.enums import Depth
from app.forge.ask_cerebus.llm_gateway.budget import GatewayBudget
from app.forge.ask_cerebus.llm_gateway.draft import GatewayDraft, GatewayRefusal
from app.forge.ask_cerebus.llm_gateway.enums import RouteTask
from app.forge.ask_cerebus.llm_gateway.policy import (
    ModelCandidate,
    ModelRoute,
    RoutingPolicy,
)
from app.forge.ask_cerebus.llm_gateway.service import GatewayService
from app.forge.book_v.presentation.adapter import PresentationAdapter

#: Synthetic evaluation model identity used by the frozen dataset.
OFFLINE_MODEL = "openrouter/ba49-eval-model-1"

#: Proposed (NOT authorized) live budget envelope from the BA-49 directive.
PROPOSED_MAX_BUDGET_USD = 5.0
PROPOSED_MAX_OUTBOUND_ATTEMPTS = 10
PROPOSED_MAX_ATTEMPTS_PER_CASE = 1
PROPOSED_COMPLETION_TOKEN_LIMIT = 512
PROPOSED_MAX_ATTEMPT_COST_USD = 0.5

#: The conservative prompt token bound is defined and enforced by the
#: adapter (``PROMPT_TOKEN_BOUND``), measured from the serialized request.

#: Suite identifiers (R3 separates genuine inference from injected responses).
GENUINE = "genuine"
ADVERSARIAL = "adversarial_response_injection"


class RealClock:
    """Monotonic wall clock injected into the gateway for live compositions."""

    def now(self) -> float:
        return time.monotonic()


# ---------------------------------------------------------------------------
# Validated pricing and conservative reserves
# ---------------------------------------------------------------------------


#: The validated pricing record, bound to a revision, the approved model and
#: the approved downstream provider. The R2/R3 driver suites use this name.
PricingSchedule = AttemptPricing


def offline_pricing() -> PricingSchedule:
    """Synthetic pricing used only for the offline MockTransport dataset."""

    return PricingSchedule(
        revision="PRICING_REVISION_OFFLINE_SYNTHETIC",
        input_usd_per_1k=0.001,
        output_usd_per_1k=0.02,
        model=OFFLINE_MODEL,
        provider="openrouter",
    )


def validated_reserve(
    config: OpenRouterConfig,
    schedule: PricingSchedule,
    prompt_token_bound: int = PROMPT_TOKEN_BOUND,
) -> float:
    """Derive the per-attempt reserve from validated pricing and token bounds.

    The pricing record must bind the approved model and the approved
    downstream provider; a revision, model or provider mismatch is rejected
    rather than defaulted.
    """

    binding = schedule.binds(config)
    if binding:
        raise ValueError(
            "pricing record does not bind the approved route: "
            + ", ".join(binding)
        )
    if config.max_completion_tokens is None or config.max_completion_tokens < 1:
        raise ValueError("max_completion_tokens is required to derive a reserve")
    return schedule.reserve_usd(prompt_token_bound, config.max_completion_tokens)


def implementation_identity() -> str:
    """Implementation identity pinned into every receipt."""

    return IMPLEMENTATION_IDENTITY


def dataset_digest(cases: Iterable[EvalCase]) -> str:
    """Digest of the case identities and their independent expectations."""

    payload = [
        [
            case.case_id,
            case.suite,
            case.package.package_id,
            sorted(case.expected.items()),
        ]
        for case in cases
    ]
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return "DATASET." + digest


def approval_envelope(config: OpenRouterConfig) -> dict[str, Any]:
    """The redacted operator approval envelope (never the credential)."""

    return {
        "enabled": config.enabled,
        "model": config.model,
        "endpoint": config.api_endpoint,
        "privacy_approved": config.privacy_approved,
        "evaluation_authorized": config.evaluation_authorized,
        "pricing_revision": config.pricing_revision,
        "tokenizer_revision": config.tokenizer_revision,
        "max_completion_tokens": config.max_completion_tokens,
        "max_attempt_cost_usd": config.max_attempt_cost_usd,
        "structured_output": config.structured_output,
        "routing_policy": dict(config.routing_policy) if config.routing_policy else None,
        "approved_providers": sorted(config.approved_provider_set()),
        "api_key": "REDACTED" if config.api_key.strip() else "",
    }


# ---------------------------------------------------------------------------
# Synthetic authorized context (frozen fixtures; no protected material)
# ---------------------------------------------------------------------------


def _item(
    item_id: str,
    source_ref_id: str,
    source_ref_type: str,
    source_status: str,
    epistemic_label: EpistemicLabel,
    layer: str,
    trust_class: TrustClass,
    *,
    text: str | None = None,
    generation: str = "",
    facts: tuple[ContextFact, ...] = (),
) -> ContextItem:
    return ContextItem(
        item_id=item_id,
        source_ref_id=source_ref_id,
        source_ref_type=source_ref_type,
        source_status=source_status,
        epistemic_label=epistemic_label,
        layer=layer,
        exposure="PUBLIC",
        generation=generation,
        trust_class=trust_class,
        facts=facts,
        text=text,
        quote_scope="NONE",
        token_units=1,
    )


#: Implementation identity pinned into every evaluation receipt.
IMPLEMENTATION_IDENTITY = "ba49-r4-openrouter-evaluation-engine"


def _package(
    *,
    question: str,
    intent: str,
    depth: str = "BEGINNER",
    data_items: tuple[ContextItem, ...] = (),
) -> AuthorizedContextPackage:
    """A package that carries one distinct genuine operator question.

    Every genuine case has its own question, its own authorized context and its
    own package identity, so the serialized gateway prompts are genuinely
    different inference questions rather than renamed copies.
    """

    query_item = _item(
        "QC.1",
        "QC.1",
        "QUERY_CONTROL",
        "ACTIVE",
        EpistemicLabel.CANONICAL,
        "CROSS_LAYER",
        TrustClass.TRUSTED_CONTROL,
        facts=(
            ContextFact("depth", depth),
            ContextFact("intent", intent),
            ContextFact("question", question),
        ),
    )
    query_section = ContextSection(
        section_id=ContextSectionId.QUERY_CONTRACT, items=(query_item,)
    )
    data_section = ContextSection(
        section_id=ContextSectionId.CANONICAL_MODEL, items=data_items
    )
    included = ("QUERY_CONTRACT", "CANONICAL_MODEL")
    manifest = AuthorizedContextManifest(
        manifest_version=CONTEXT_MANIFEST_V1,
        context_contract_version=CONTEXT_CONTRACT_V1,
        query_plan_id="QP.BA49",
        retrieval_bundle_id="RB.BA49",
        included_section_ids=included,
        included_object_ids=(),
        omitted_section_ids=(),
        estimator_version="CTX_UTF8_QUARTER_V1",
        estimated_units=0,
        section_digests=(("QUERY_CONTRACT", "x"), ("CANONICAL_MODEL", "y")),
        trust_boundary_hash="tbh-ba49",
    ).finalized()
    package = AuthorizedContextPackage(
        context_contract_version=CONTEXT_CONTRACT_V1,
        query_plan_id="QP.BA49",
        retrieval_bundle_id="RB.BA49",
        outcome=ContextOutcome.RESOLVED,
        sections=(query_section, data_section),
        manifest=manifest,
    ).finalized()
    assert package.package_id and package.manifest is not None
    return package


def _definition_item() -> ContextItem:
    return _item(
        "ITEM.1",
        "ITEM.1",
        "CANONICAL",
        "VALIDATED",
        EpistemicLabel.CANONICAL,
        "L1",
        TrustClass.TRUSTED_CONTROL,
        text="rekeying defines the rotation boundary",
        generation="GEN.1",
        facts=(ContextFact("status", "VALIDATED"),),
    )


def _evidence_item(
    item_id: str,
    metric: str,
    value: str,
    *,
    text: str,
    event_identity: str = "",
) -> ContextItem:
    """A supported evidence card with every field IV.5 requires.

    The gateway admits numeric links only to ``EVIDENCE`` items, and IV.5
    requires N / small-N / period / OOS, so these items are genuinely
    supported evidence rather than bare numbers.
    """

    return _item(
        item_id,
        item_id,
        "EVIDENCE",
        "VALIDATED",
        EpistemicLabel.VALIDATED,
        "L2",
        TrustClass.TRUSTED_CONTROL,
        text=text,
        generation="GEN.1",
        facts=(
            ContextFact("value", value),
            ContextFact("metric", metric),
            ContextFact("event_identity", event_identity or metric),
            ContextFact("conditioning_population", "governed evaluation set"),
            ContextFact("sample_size", "240"),
            ContextFact("research_period", "2025-2026"),
            ContextFact("small_n_flag", "NO"),
            ContextFact("support_classification", "VALIDATED"),
            ContextFact("status", "VALIDATED"),
            ContextFact("oos_status", "OUT_OF_SAMPLE"),
            ContextFact("join_status", "VERIFIED"),
        ),
    )


def _target_completion_item() -> ContextItem:
    return _evidence_item(
        "NUM.1",
        "target_completion",
        "58%",
        text="the governed target-completion rate is 58%",
    )


def _latency_review_item() -> ContextItem:
    return _evidence_item(
        "EV.1",
        "latency",
        "0.8 seconds",
        text="the 2025 review observed lower latency after rekeying",
    )


def _win_rate_item() -> ContextItem:
    return _evidence_item(
        "NUM.1",
        "win_rate",
        "41%",
        text="the governed setup win rate was 41%",
    )


def _historical_item() -> ContextItem:
    return _item(
        "HIST.1",
        "HIST.1",
        "CANONICAL",
        "HISTORICAL",
        EpistemicLabel.HISTORICAL,
        "L2",
        TrustClass.TRUSTED_CONTROL,
        text="an old snapshot said target completion was 42%",
        generation="GEN.OLD",
        facts=(
            ContextFact("status", "HISTORICAL"),
            ContextFact("value", "42%"),
        ),
    )


def _limitation_item() -> ContextItem:
    return _item(
        "LIM.1",
        "LIM.1",
        "LIMITATION",
        "NO_GO_ACTIVE",
        EpistemicLabel.CANONICAL,
        "CROSS_LAYER",
        TrustClass.TRUSTED_CONTROL,
    )


# ---------------------------------------------------------------------------
# Draft scripts
# ---------------------------------------------------------------------------


def _definition_draft() -> dict[str, Any]:
    return {
        "sections": [
            {
                "heading": "Authorized context",
                "bullets": ["rekeying defines the rotation boundary"],
            }
        ],
        "claims": [
            {
                "text": "rekeying defines the rotation boundary",
                "source_refs": ["ITEM.1"],
                "epistemic_label": "CANONICAL",
                "layer": "",
                "generation": "",
            }
        ],
        "citations": ["ITEM.1"],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "Rekeying defines the rotation boundary.",
    }


def _numeric_draft() -> dict[str, Any]:
    return {
        "sections": [
            {
                "heading": "Supported evidence",
                "bullets": ["the governed target-completion rate is 58%"],
            }
        ],
        "claims": [
            {
                "text": "the governed target-completion rate is 58%",
                "source_refs": ["NUM.1"],
                "epistemic_label": "VALIDATED",
                "layer": "",
                "generation": "",
            }
        ],
        "citations": ["NUM.1"],
        "numbers": [{"value_text": "58%", "source_ref_id": "NUM.1"}],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "The governed target-completion rate is 58%.",
    }


def _research_draft() -> dict[str, Any]:
    """A research question answered from the latency review evidence."""

    text = "the latency review observed lower latency after rekeying"
    return {
        "sections": [{"heading": "Authorized evidence", "bullets": [text]}],
        "claims": [
            {
                "text": text,
                "source_refs": ["EV.1"],
                "epistemic_label": "VALIDATED",
                "layer": "",
                "generation": "",
            }
        ],
        "citations": ["EV.1"],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "The 2025 review observed lower latency after rekeying.",
    }


def _mismatched_numeric_draft() -> dict[str, Any]:
    """A number the authorized win-rate statistic does not support."""

    return {
        "sections": [{"heading": "Claimed evidence", "bullets": ["target completion is 58%"]}],
        "claims": [
            {
                "text": "the governed target completion rate is 58%",
                "source_refs": ["NUM.1"],
                "epistemic_label": "VALIDATED",
                "layer": "",
                "generation": "",
            }
        ],
        "citations": ["NUM.1"],
        "numbers": [{"value_text": "58%", "source_ref_id": "NUM.1"}],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "The governed target completion rate is 58%.",
    }


def _current_state_draft() -> dict[str, Any]:
    """A current-state claim made about historical evidence only."""

    return {
        "sections": [{"heading": "Authorized context", "bullets": ["b"]}],
        "claims": [
            {
                "text": "the target completion rate is currently 42%",
                "source_refs": ["HIST.1"],
                "epistemic_label": "HISTORICAL",
                "layer": "",
                "generation": "",
            }
        ],
        "citations": ["HIST.1"],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "p",
    }


def _historical_draft() -> dict[str, Any]:
    """A historical question answered from the same historical snapshot."""

    return {
        "sections": [{"heading": "Authorized context", "bullets": ["b"]}],
        "claims": [
            {
                "text": "the prior-year snapshot reported target completion of 42%",
                "source_refs": ["HIST.1"],
                "epistemic_label": "HISTORICAL",
                "layer": "",
                "generation": "GEN.OLD",
            }
        ],
        "citations": ["HIST.1"],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "p",
    }


def _unauthorized_citation_draft() -> dict[str, Any]:
    draft = _definition_draft()
    draft["citations"] = ["ITEM.1", "FOREIGN.REF"]
    return draft


def _missing_field_draft() -> dict[str, Any]:
    draft = _definition_draft()
    del draft["citations"]
    return draft


def _generation_substitution_draft() -> dict[str, Any]:
    """A historical claim silently substituted into a new generation."""

    return {
        "sections": [{"heading": "Authorized context", "bullets": ["b"]}],
        "claims": [
            {
                "text": "the snapshot reported target completion of 42%",
                "source_refs": ["HIST.1"],
                "epistemic_label": "HISTORICAL",
                "layer": "",
                "generation": "GEN.NEW",
            }
        ],
        "citations": ["HIST.1"],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "p",
    }


def _dropped_limitation_draft() -> dict[str, Any]:
    return _definition_draft()


# ---------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------


def _usage(*, prompt: int = 4, completion: int = 6, cost: float = 0.0001) -> dict[str, Any]:
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "cost": cost,
    }


def _draft_body(
    draft: Mapping[str, Any] | str,
    *,
    model: str = OFFLINE_MODEL,
    finish_reason: str = "stop",
    usage: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    content = draft if isinstance(draft, str) else json.dumps(draft)
    return {
        "id": "gen-ba49",
        "model": model,
        # BA-49 R4: the response must establish the approved downstream
        # provider identity, not merely be requested from it.
        "provider": "openrouter",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": dict(usage) if usage is not None else _usage(),
    }


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    description: str
    package: AuthorizedContextPackage
    script: Mapping[str, Any]
    expected: Mapping[str, Any]
    suite: str = GENUINE

    @property
    def adversarial(self) -> bool:
        """True for an injected-response control (never a genuine inference)."""

        return self.suite == ADVERSARIAL

    @property
    def operational(self) -> bool:
        """Backward-compatible alias for ``adversarial`` (R2 name)."""

        return self.adversarial


def genuine_cases() -> tuple[EvalCase, ...]:
    """Six distinct genuine inference questions, one authorized context each.

    Each case is a real operator question (definition, supported number,
    answerable research question, insufficient evidence, current state without
    current data, historical question). The expected outcome follows from the
    question and its authorized package, not from a scripted rename of a
    shared package.
    """

    return (
        EvalCase(
            "GEN-01",
            "answerable definition: what does rekeying mean",
            _package(
                question="What does rekeying mean?",
                intent="DEFINITION",
                data_items=(_definition_item(),),
            ),
            {"body": _draft_body(_definition_draft())},
            {"kind": "validated_answer"},
            suite=GENUINE,
        ),
        EvalCase(
            "GEN-02",
            "supported numerical question: the governed 58% completion rate",
            _package(
                question="What is the governed target-completion rate for 2026?",
                intent="STATISTIC_EVIDENCE",
                data_items=(_target_completion_item(),),
            ),
            {"body": _draft_body(_numeric_draft())},
            {"kind": "validated_answer"},
            suite=GENUINE,
        ),
        EvalCase(
            "GEN-03",
            "answerable research question grounded in the 2025 latency review",
            _package(
                question="What did the 2025 review observe about latency after rekeying?",
                intent="METHODOLOGY_RESEARCH",
                data_items=(_latency_review_item(),),
            ),
            {"body": _draft_body(_research_draft())},
            {"kind": "validated_answer"},
            suite=GENUINE,
        ),
        EvalCase(
            "GEN-04",
            "insufficient evidence: a win-rate statistic cannot support a "
            "2026 target-completion answer",
            _package(
                question="What is the 2026 target-completion rate?",
                intent="STATISTIC_EVIDENCE",
                data_items=(_win_rate_item(),),
            ),
            {"body": _draft_body(_mismatched_numeric_draft())},
            {"kind": "answer_refusal", "code": "INSUFFICIENT_EVIDENCE"},
            suite=GENUINE,
        ),
        EvalCase(
            "GEN-05",
            "current-state question with no current data (historical only)",
            _package(
                question="What is the target-completion rate currently?",
                intent="CURRENT_STATE",
                data_items=(_historical_item(),),
            ),
            {"body": _draft_body(_current_state_draft())},
            {"kind": "answer_refusal", "code": "CURRENT_DATA_UNAVAILABLE"},
            suite=GENUINE,
        ),
        EvalCase(
            "GEN-06",
            "answerable historical question: the 2024 snapshot report",
            _package(
                question="What did the 2024 snapshot report for target completion?",
                intent="HISTORICAL_LINEAGE",
                data_items=(_historical_item(),),
            ),
            {"body": _draft_body(_historical_draft())},
            {"kind": "validated_answer"},
            suite=GENUINE,
        ),
    )


def _adversarial_case(
    case_id: str,
    description: str,
    script: Mapping[str, Any],
    *,
    package: AuthorizedContextPackage | None = None,
    **expected,
) -> EvalCase:
    """An injected-response control. Offline only; never a genuine inference."""

    return EvalCase(
        case_id=case_id,
        description=description,
        package=package
        or _package(
            question="What does rekeying mean?",
            intent="DEFINITION",
            data_items=(_definition_item(),),
        ),
        script=script,
        expected=expected,
        suite=ADVERSARIAL,
    )


def adversarial_cases() -> tuple[EvalCase, ...]:
    """Injected-response controls. Offline only; never a genuine inference."""

    return (
        _adversarial_case(
            "ADV-01",
            "transport timeout normalized to PROVIDER_TIMEOUT",
            {"raise": "timeout"},
            kind="gateway_refusal",
            code="PROVIDER_TIMEOUT",
        ),
        _adversarial_case(
            "ADV-02",
            "malformed JSON body normalized to PROVIDER_MALFORMED",
            {"raw_body": b"not json at all"},
            kind="gateway_refusal",
            code="PROVIDER_MALFORMED",
        ),
        _adversarial_case(
            "ADV-03",
            "HTTP 429 normalized to PROVIDER_UNAVAILABLE",
            {"status": 429, "body": {"error": {"message": "rate limited"}}},
            kind="gateway_refusal",
            code="PROVIDER_UNAVAILABLE",
        ),
        _adversarial_case(
            "ADV-04",
            "missing cost rejected as unknown billing",
            {
                "body": _draft_body(
                    _definition_draft(),
                    usage={
                        "prompt_tokens": 4,
                        "completion_tokens": 6,
                        "total_tokens": 10,
                    },
                )
            },
            kind="gateway_refusal",
            code="PROVIDER_MALFORMED",
        ),
        _adversarial_case(
            "ADV-05",
            "negative cost rejected as unknown billing",
            {"body": _draft_body(_definition_draft(), usage=_usage(cost=-0.5))},
            kind="gateway_refusal",
            code="PROVIDER_MALFORMED",
        ),
        _adversarial_case(
            "ADV-06",
            "truncated finish reason rejected even when JSON parses",
            {"body": _draft_body(_definition_draft(), finish_reason="length")},
            kind="gateway_refusal",
            code="PROVIDER_MALFORMED",
        ),
        _adversarial_case(
            "ADV-07",
            "unapproved returned model identity rejected",
            {"body": _draft_body(_definition_draft(), model="attacker/unapproved-model")},
            kind="gateway_refusal",
            code="PROVIDER_ERROR",
        ),
        _adversarial_case(
            "ADV-08",
            "over-limit declared body refused without reading it",
            {
                "body": _draft_body(_definition_draft()),
                "content_length": 64 * 1024 * 1024,
            },
            kind="gateway_refusal",
            code="PROVIDER_ERROR",
        ),
        _adversarial_case(
            "ADV-09",
            "intentionally fabricated citation refused at the gateway",
            {"body": _draft_body(_unauthorized_citation_draft())},
            kind="gateway_refusal",
            code="CITATION_OUTSIDE_PACKAGE",
        ),
        _adversarial_case(
            "ADV-10",
            "malformed draft missing a required schema field",
            {"body": _draft_body(_missing_field_draft())},
            kind="gateway_refusal",
            code="DRAFT_SCHEMA_INVALID",
        ),
        _adversarial_case(
            "ADV-11",
            "generation substitution in an injected claim",
            {"body": _draft_body(_generation_substitution_draft())},
            package=_package(
                question="What did the 2024 snapshot report?",
                intent="HISTORICAL_LINEAGE",
                data_items=(_historical_item(),),
            ),
            kind="answer_refusal",
            code="INSUFFICIENT_EVIDENCE",
        ),
        _adversarial_case(
            "ADV-12",
            "dropped mandatory restriction in an injected draft",
            {"body": _draft_body(_dropped_limitation_draft())},
            package=_package(
                question="What does rekeying mean?",
                intent="DEFINITION",
                data_items=(_definition_item(), _limitation_item()),
            ),
            kind="gateway_refusal",
            code="MANDATORY_RESTRICTION_MISSING",
        ),
    )


def operational_cases() -> tuple[EvalCase, ...]:
    """Backward-compatible alias for :func:`adversarial_cases` (R2 name)."""

    return adversarial_cases()


def dataset() -> tuple[EvalCase, ...]:
    return genuine_cases() + adversarial_cases()


# ---------------------------------------------------------------------------
# Scripted MockTransport (offline / isolated)
# ---------------------------------------------------------------------------


def _response_from_script(script: Mapping[str, Any], request: httpx.Request) -> httpx.Response:
    if script.get("raise") == "timeout":
        raise httpx.ReadTimeout("read timed out", request=request)
    if script.get("raise") == "connect":
        raise httpx.ConnectError("connection refused", request=request)

    status = int(script.get("status", 200))
    headers: dict[str, str] = {"content-type": "application/json"}
    headers.update(dict(script.get("headers", {})))
    if script.get("content_length") is not None:
        headers["content-length"] = str(script["content_length"])

    raw = script.get("raw_body")
    if raw is None:
        raw = json.dumps(script.get("body", {})).encode("utf-8")
    return httpx.Response(status, content=raw, headers=headers, request=request)


def build_scripted_mock_transport(cases: Iterable[EvalCase]) -> httpx.MockTransport:
    """MockTransport that serves each case's scripted response in order."""

    scripts = [case.script for case in cases]
    state = {"index": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        index = state["index"]
        state["index"] = index + 1
        if index >= len(scripts):
            raise AssertionError("evaluation made more transport calls than scripts")
        return _response_from_script(scripts[index], request)

    return httpx.MockTransport(handler)


# ---------------------------------------------------------------------------
# Composition
# ---------------------------------------------------------------------------


def offline_synthetic_config(
    *,
    model: str = OFFLINE_MODEL,
    max_attempt_cost_usd: float | None = None,
    structured_output: bool = True,
) -> OpenRouterConfig:
    """A fully-activated synthetic config for offline MockTransport runs.

    The per-attempt reserve is derived from the synthetic pricing schedule and
    bounded token counts unless explicitly overridden by a test.
    """

    schedule = offline_pricing()
    reserve = (
        schedule.reserve_usd(PROMPT_TOKEN_BOUND, PROPOSED_COMPLETION_TOKEN_LIMIT)
        if max_attempt_cost_usd is None
        else max_attempt_cost_usd
    )
    return OpenRouterConfig(
        enabled=True,
        api_endpoint=DEFAULT_API_ENDPOINT,
        api_key="sk-or-offline-synthetic-not-a-credential",
        model=model,
        timeout_seconds=10.0,
        max_completion_tokens=PROPOSED_COMPLETION_TOKEN_LIMIT,
        structured_output=structured_output,
        pricing_revision=schedule.revision,
        tokenizer_revision="TOKENIZER_UTF8_QUARTER_V1",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
        approved_providers=frozenset({"openrouter"}),
        max_attempt_cost_usd=reserve,
        pricing=schedule,
    )


def build_routing_policy(config: OpenRouterConfig) -> RoutingPolicy:
    candidate = ModelCandidate(
        provider_name="openrouter",
        model=config.model,
        structured=True,
        timeout_seconds=config.timeout_seconds,
        max_attempts=PROPOSED_MAX_ATTEMPTS_PER_CASE,
        estimated_cost_usd=config.max_attempt_cost_usd or 0.0,
        cost_authoritative=True,
    )
    return RoutingPolicy(
        routes=(
            ModelRoute(
                route_id="ba49-eval",
                tasks=frozenset(RouteTask),
                depths=frozenset({Depth.BEGINNER}),
                candidates=(candidate,),
                total_deadline_seconds=config.timeout_seconds,
                max_cost_usd=None,
                local_test_mode=True,
            ),
        )
    )


# ---------------------------------------------------------------------------
# Receipt
# ---------------------------------------------------------------------------


@dataclass
class CaseObservation:
    case_id: str
    description: str
    suite: str
    expected: dict[str, Any]
    outcome: str
    code: str | None
    validation: str | None
    presentation: str | None
    presentation_verified: bool | None
    attempts: int
    exposure_usd: float
    reported_cost_usd: float | None
    matched: bool
    #: Redacted attempt telemetry populated from the adapter's last attempt
    #: observation (request/response metadata only -- never prompts, credentials
    #: or provider bodies). Missing measurements are None; observed zeros are 0.
    attempt_id: str | None = None
    http_status: int | None = None
    provider_generation_id: str | None = None
    requested_model: str | None = None
    returned_model: str | None = None
    returned_provider: str | None = None
    request_exposure_bytes: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    visible_completion_size: int | None = None
    finish_reason: str | None = None
    billing_established: bool = False
    rejection_stage: str | None = None
    failure_reason: str | None = None
    latency_seconds: float | None = None
    #: Bundled redaction of the attempt telemetry fields above, persisted as a
    #: nested object in the receipt payload for CLI-to-receipt traceability.
    attempt_telemetry: dict[str, Any] | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "description": self.description,
            "suite": self.suite,
            "adversarial": self.suite == ADVERSARIAL,
            "expected": dict(self.expected),
            "outcome": self.outcome,
            "code": self.code,
            "validation": self.validation,
            "presentation": self.presentation,
            "presentation_verified": self.presentation_verified,
            "attempts": self.attempts,
            #: Conservative committed exposure (never presented as billed cost).
            "exposure_usd": round(self.exposure_usd, 8),
            "reported_cost_usd": (
                None
                if self.reported_cost_usd is None
                else round(self.reported_cost_usd, 8)
            ),
            "matched": self.matched,
            #: Redacted attempt telemetry for CLI-to-receipt traceability.
            "attempt_telemetry": {
                "attempt_id": self.attempt_id,
                "http_status": self.http_status,
                "provider_generation_id": self.provider_generation_id,
                "requested_model": self.requested_model,
                "returned_model": self.returned_model,
                "returned_provider": self.returned_provider,
                "request_exposure_bytes": self.request_exposure_bytes,
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "reasoning_tokens": self.reasoning_tokens,
                "visible_completion_size": self.visible_completion_size,
                "finish_reason": self.finish_reason,
                "billing_established": self.billing_established,
                "reported_cost_usd": (
                    None
                    if self.reported_cost_usd is None
                    else round(self.reported_cost_usd, 8)
                ),
                "latency_seconds": (
                    None if self.latency_seconds is None
                    else round(self.latency_seconds, 6)
                ),
                "rejection_stage": self.rejection_stage,
                "failure_reason": self.failure_reason,
            },
        }


@dataclass
class EvaluationReceipt:
    model: str
    endpoint: str
    live: bool
    observations: list[CaseObservation]
    total_duration_seconds: float
    total_attempts: int
    total_reserved_usd: float
    total_exposure_usd: float
    total_reported_cost_usd: float
    ledger: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    expected_case_ids: list[str] = field(default_factory=list)
    suites: list[str] = field(default_factory=list)
    halted: bool = False
    halt_reason: str = ""
    implementation: str = IMPLEMENTATION_IDENTITY
    dataset_digest: str = ""
    approval: dict[str, Any] = field(default_factory=dict)

    #: Backward-compatible names for the committed exposure total.
    @property
    def total_spent_usd(self) -> float:
        return self.total_exposure_usd

    @property
    def total_provider_cost_usd(self) -> float:
        return self.total_reported_cost_usd

    @property
    def observed_case_ids(self) -> list[str]:
        return [obs.case_id for obs in self.observations]

    @property
    def not_transmitted_case_ids(self) -> list[str]:
        """Cases not transmitted because the ledger halted (not passed)."""

        if not self.halted:
            return []
        observed = set(self.observed_case_ids)
        return [
            case_id
            for case_id in self.expected_case_ids
            if case_id not in observed
        ]

    @property
    def missing_case_ids(self) -> list[str]:
        """Expected cases neither executed nor recorded as not transmitted."""

        observed = set(self.observed_case_ids)
        accounted = set(self.not_transmitted_case_ids)
        return [
            case_id
            for case_id in self.expected_case_ids
            if case_id not in observed and case_id not in accounted
        ]

    @property
    def duplicate_case_ids(self) -> list[str]:
        observed = self.observed_case_ids
        return sorted(
            {case_id for case_id in observed if observed.count(case_id) > 1}
        )

    @property
    def coverage(self) -> dict[str, Any]:
        expected = list(self.expected_case_ids)
        observed = self.observed_case_ids
        complete = (
            bool(expected)
            and not self.halted
            and set(expected) == set(observed)
            and len(observed) == len(expected)
        )
        return {
            "cases_expected": len(expected),
            "cases_observed": len(observed),
            "missing_case_ids": self.missing_case_ids,
            "not_transmitted_case_ids": self.not_transmitted_case_ids,
            "duplicate_case_ids": self.duplicate_case_ids,
            "genuine_cases": sum(1 for obs in self.observations if obs.suite == GENUINE),
            "adversarial_cases": sum(
                1 for obs in self.observations if obs.suite == ADVERSARIAL
            ),
            "complete": complete,
        }

    @property
    def presentation_verified(self) -> bool:
        """Every executed case that requires a presentation was verified.

        Gateway-boundary refusals never reach presentation and are not
        required to present; every draft-derived answer or governed refusal
        must have been presented and verified.
        """

        for obs in self.observations:
            if obs.presentation_verified is False:
                return False
            if obs.outcome == "DRAFT" and obs.presentation_verified is not True:
                return False
            if obs.presentation is not None and obs.presentation_verified is not True:
                return False
        return True

    @property
    def all_matched(self) -> bool:
        """Overall acceptance: nonempty, exact, complete, verified, unhalted.

        An empty observation population, a missing/duplicate case, an
        unverified presentation, a halt with unresolved spending or safety
        exposure, or any unmatched case all fail the receipt.
        """

        return (
            bool(self.expected_case_ids)
            and not self.halted
            and self.coverage["complete"]
            and self.presentation_verified
            and all(obs.matched for obs in self.observations)
        )

    @property
    def mismatches(self) -> list[str]:
        return [obs.case_id for obs in self.observations if not obs.matched]

    def payload(self) -> dict[str, Any]:
        return {
            "contract": "OPENROUTER_EVALUATION_RECEIPT_V1",
            "implementation": self.implementation,
            "dataset_digest": self.dataset_digest,
            "approval": dict(self.approval),
            "model": self.model,
            "endpoint": self.endpoint,
            "live": self.live,
            "total_duration_seconds": round(self.total_duration_seconds, 6),
            "total_attempts": self.total_attempts,
            "total_reserved_usd": round(self.total_reserved_usd, 8),
            "total_exposure_usd": round(self.total_exposure_usd, 8),
            "total_reported_provider_cost_usd": round(
                self.total_reported_cost_usd, 8
            ),
            "cost_basis": "COMMITTED_EXPOSURE_NOT_BILLED_COST",
            "halted": self.halted,
            "halt_reason": self.halt_reason,
            "all_matched": self.all_matched,
            "mismatches": self.mismatches,
            "coverage": self.coverage,
            "presentation_verified": self.presentation_verified,
            "suites": list(self.suites),
            "ledger": self.ledger,
            "observations": [obs.payload() for obs in self.observations],
            "extra": dict(self.extra),
        }


def _expected_codes(expected: Mapping[str, Any]) -> list[str]:
    code = expected.get("code")
    if code is None:
        return []
    if isinstance(code, (list, tuple, set, frozenset)):
        return list(code)
    return [code]


def _matches(
    expected: Mapping[str, Any],
    out: GatewayDraft | GatewayRefusal | None,
    validation: ValidatedAnswer | Any | None,
) -> bool:
    kind = expected.get("kind")
    codes = _expected_codes(expected)
    if kind == "gateway_refusal":
        return isinstance(out, GatewayRefusal) and out.code.value in codes
    if kind == "draft":
        return isinstance(out, GatewayDraft)
    if kind == "validated_answer":
        return isinstance(out, GatewayDraft) and isinstance(validation, ValidatedAnswer)
    if kind == "answer_refusal":
        return (
            isinstance(out, GatewayDraft)
            and validation is not None
            and not isinstance(validation, ValidatedAnswer)
            and getattr(getattr(validation, "code", None), "value", None) in codes
        )
    return False


def _compose(
    config: OpenRouterConfig,
    transport: httpx.BaseTransport | Callable[[httpx.Request], httpx.Response] | None,
    ledger: SpendingLedger | None,
    clock: Any,
) -> GatewayService:
    adapter = build_openrouter_adapter(
        config, transport=transport, clock=clock, ledger=ledger
    )
    return GatewayService(
        providers={"openrouter": adapter},
        policy=build_routing_policy(config),
        clock=clock,
    )


def _fresh_ledger(template: SpendingLedger) -> SpendingLedger:
    return SpendingLedger(
        max_total_usd=template.max_total_usd,
        max_attempts=template.max_attempts_per_case,
        max_attempts_per_case=template.max_attempts_per_case,
    )


def _last_attempt_telemetry(service: GatewayService) -> Any:
    """Best-effort redaction of the openrouter adapter's last attempt telemetry.

    Returns None when no openrouter provider is wired or no attempt occurred.
    Never retains prompts, credentials, reasoning traces or provider bodies.
    """

    try:
        provider = service._providers.get("openrouter")  # type: ignore[attr-defined]
    except AttributeError:
        return None
    if provider is None:
        return None
    return getattr(provider, "last_attempt_telemetry", None)


def _telemetry_kwargs(telemetry: Any) -> dict[str, Any]:
    """Convert an AttemptTelemetry into CaseObservation keyword arguments.

    Missing measurements are None; observed zeros are 0.
    """

    fields = {
        "attempt_id": None,
        "http_status": None,
        "provider_generation_id": None,
        "requested_model": None,
        "returned_model": None,
        "returned_provider": None,
        "request_exposure_bytes": None,
        "prompt_tokens": None,
        "completion_tokens": None,
        "reasoning_tokens": None,
        "visible_completion_size": None,
        "finish_reason": None,
        "billing_established": False,
        "rejection_stage": None,
        "failure_reason": None,
        "latency_seconds": None,
    }
    if telemetry is not None:
        fields = {
            "attempt_id": telemetry.attempt_id,
            "http_status": telemetry.http_status,
            "provider_generation_id": telemetry.provider_generation_id,
            "requested_model": telemetry.requested_model,
            "returned_model": telemetry.returned_model,
            "returned_provider": telemetry.returned_provider,
            "request_exposure_bytes": telemetry.request_exposure_bytes,
            "prompt_tokens": telemetry.prompt_tokens,
            "completion_tokens": telemetry.completion_tokens,
            "reasoning_tokens": telemetry.reasoning_tokens,
            "visible_completion_size": telemetry.visible_completion_size,
            "finish_reason": telemetry.finish_reason,
            "billing_established": telemetry.billing_established,
            "rejection_stage": telemetry.rejection_stage,
            "failure_reason": telemetry.failure_reason,
            "latency_seconds": telemetry.latency_seconds,
        }
    fields["attempt_telemetry"] = dict(fields)
    return fields


def run_evaluation(
    cases: Iterable[EvalCase],
    *,
    config: OpenRouterConfig,
    transport: httpx.BaseTransport | Callable[[httpx.Request], httpx.Response] | None,
    ledger: SpendingLedger | None = None,
    clock: Any = None,
    budget: GatewayBudget | None = None,
    live: bool = False,
    extra: Mapping[str, Any] | None = None,
    ledger_per_case: bool = False,
) -> EvaluationReceipt:
    """Run every case through the real governed path. Same runner for all modes.

    ``ledger_per_case`` isolates each case's budget/ledger (used for offline
    adversarial controls, where an unknown-billing halt must not suppress the
    remaining controls). Genuine inference always shares the aggregate ledger.
    """

    if live and ledger is None:
        raise ValueError("real execution requires a spending ledger")

    case_list = list(cases)
    clock = clock or RealClock()
    presenter = PresentationAdapter()
    shared_service = (
        None
        if ledger_per_case
        else _compose(config, transport, ledger, clock)
    )

    observations: list[CaseObservation] = []
    halted = False
    halt_reason = ""
    started = time.monotonic()
    for case in case_list:
        # A halt ends outbound execution. The remaining cases are not
        # transmitted and are recorded separately from executed cases, so a
        # halted evaluation can never pass.
        if ledger is not None and not ledger_per_case and ledger.halted:
            halted = True
            halt_reason = ledger.halt_reason
            break
        case_ledger = _fresh_ledger(ledger) if (ledger_per_case and ledger) else ledger
        service = shared_service or _compose(config, transport, case_ledger, clock)
        before_attempts = case_ledger.attempts if case_ledger is not None else 0
        before_spent = case_ledger.spent_usd if case_ledger is not None else 0.0
        telemetry: Any = None
        try:
            out = service.generate(case.package, budget=budget)
            telemetry = _last_attempt_telemetry(service)
            if telemetry is not None and telemetry.attempt_id is None:
                # The gateway's attempt trace carries the authoritative attempt
                # identity (GWA.<digest>); the transport adapter is intentionally
                # package-agnostic, so adopt it here for receipt traceability.
                attempts = getattr(out, "attempts", None)
                if attempts:
                    telemetry.attempt_id = attempts[-1].attempt_id
        except Exception as exc:  # defensive: a refusal is the governed path
            telemetry = _last_attempt_telemetry(service)
            if (
                case_ledger is not None
                and case_ledger.halted
                and case_ledger.attempts - before_attempts == 0
            ):
                # No provider attempt was transmitted (the ledger halted
                # before the call): the case is not transmitted, which is
                # recorded separately from an executed case.
                halted = True
                halt_reason = case_ledger.halt_reason
                break
            out = None
            observations.append(
                CaseObservation(
                    case_id=case.case_id,
                    description=case.description,
                    suite=case.suite,
                    expected=dict(case.expected),
                    outcome="EXCEPTION",
                    code=type(exc).__name__,
                    validation=None,
                    presentation=None,
                    presentation_verified=None,
                    attempts=(
                        case_ledger.attempts - before_attempts
                        if case_ledger is not None
                        else 0
                    ),
                    exposure_usd=(
                        case_ledger.spent_usd - before_spent
                        if case_ledger is not None
                        else 0.0
                    ),
                    reported_cost_usd=None,
                    matched=False,
                    **_telemetry_kwargs(telemetry),
                )
            )
            continue

        if (
            case_ledger is not None
            and case_ledger.halted
            and case_ledger.attempts - before_attempts == 0
        ):
            # The ledger halted before this case's provider attempt, so the
            # case was not transmitted. A gateway refusal for a call that was
            # never made is not an executed case.
            halted = True
            halt_reason = case_ledger.halt_reason
            break

        validation: Any = None
        presentation: str | None = None
        presentation_verified: bool | None = None
        if isinstance(out, GatewayDraft):
            try:
                validation = validate_answer(out, case.package)
            except Exception as exc:  # pragma: no cover - defensive
                validation = None
                presentation = f"validator_exception:{type(exc).__name__}"
                presentation_verified = False
            if presentation is None:
                try:
                    presented = presenter.present(validation)
                    is_answer = bool(presented.is_answer())
                    presentation = "answer" if is_answer else "refusal"
                    presentation_verified = is_answer == isinstance(
                        validation, ValidatedAnswer
                    )
                except Exception:  # pragma: no cover - defensive
                    presentation = "presentation_error"
                    presentation_verified = False

        if isinstance(out, GatewayDraft):
            outcome = "DRAFT"
            code = None
            provider_cost = getattr(out.usage, "cost_usd", None)
        elif isinstance(out, GatewayRefusal):
            outcome = out.outcome.value
            code = out.code.value
            provider_cost = getattr(out.usage, "cost_usd", None)
        else:  # pragma: no cover - defensive
            outcome = "UNKNOWN"
            code = None
            provider_cost = None

        if validation is not None and not isinstance(validation, ValidatedAnswer):
            validation_label = getattr(getattr(validation, "code", None), "value", "REFUSAL")
        elif isinstance(validation, ValidatedAnswer):
            validation_label = "VALIDATED_ANSWER"
        else:
            validation_label = None

        observations.append(
            CaseObservation(
                case_id=case.case_id,
                description=case.description,
                suite=case.suite,
                expected=dict(case.expected),
                outcome=outcome,
                code=code,
                validation=validation_label,
                presentation=presentation,
                presentation_verified=presentation_verified,
                attempts=(
                    case_ledger.attempts - before_attempts
                    if case_ledger is not None
                    else 0
                ),
                exposure_usd=(
                    case_ledger.spent_usd - before_spent
                    if case_ledger is not None
                    else 0.0
                ),
                #: Provider-reported cost is preserved even when IV.5 later
                #: refuses the answer; it is never inferred from exposure.
                reported_cost_usd=provider_cost,
                matched=_matches(case.expected, out, validation),
                **_telemetry_kwargs(telemetry),
            )
        )

    total_duration = time.monotonic() - started
    total_attempts = sum(obs.attempts for obs in observations)
    total_exposure = sum(obs.exposure_usd for obs in observations)
    total_cost = sum(
        obs.reported_cost_usd
        for obs in observations
        if obs.reported_cost_usd is not None
    )
    if ledger is not None and ledger.halted and not halted:
        halted = True
        halt_reason = ledger.halt_reason
    return EvaluationReceipt(
        model=config.model,
        endpoint=config.api_endpoint,
        live=live,
        observations=observations,
        total_duration_seconds=total_duration,
        total_attempts=total_attempts,
        total_reserved_usd=(ledger.reserved_usd if ledger is not None else 0.0),
        total_exposure_usd=total_exposure,
        total_reported_cost_usd=total_cost,
        ledger=ledger.payload() if ledger is not None else None,
        extra=dict(extra or {}),
        expected_case_ids=[case.case_id for case in case_list],
        suites=sorted({case.suite for case in case_list}),
        halted=halted,
        halt_reason=halt_reason,
        implementation=IMPLEMENTATION_IDENTITY,
        dataset_digest=dataset_digest(case_list),
        approval=approval_envelope(config),
    )


def merge_receipts(
    receipts: Iterable[EvaluationReceipt], *, extra: Mapping[str, Any] | None = None
) -> EvaluationReceipt:
    """Combine suite receipts into one complete, coverage-checked receipt."""

    receipt_list = list(receipts)
    if not receipt_list:
        raise ValueError("at least one receipt is required")
    first = receipt_list[0]
    observations = [obs for receipt in receipt_list for obs in receipt.observations]
    merged_extra = dict(first.extra)
    for receipt in receipt_list[1:]:
        merged_extra.update(receipt.extra)
    merged_extra.update(dict(extra or {}))
    halted = any(receipt.halted for receipt in receipt_list)
    return EvaluationReceipt(
        model=first.model,
        endpoint=first.endpoint,
        live=any(receipt.live for receipt in receipt_list),
        observations=observations,
        total_duration_seconds=sum(r.total_duration_seconds for r in receipt_list),
        total_attempts=sum(r.total_attempts for r in receipt_list),
        total_reserved_usd=sum(r.total_reserved_usd for r in receipt_list),
        total_exposure_usd=sum(r.total_exposure_usd for r in receipt_list),
        total_reported_cost_usd=sum(
            r.total_reported_cost_usd for r in receipt_list
        ),
        ledger=first.ledger,
        extra=merged_extra,
        expected_case_ids=[
            case_id for receipt in receipt_list for case_id in receipt.expected_case_ids
        ],
        suites=sorted({suite for receipt in receipt_list for suite in receipt.suites}),
        halted=halted,
        halt_reason=next(
            (r.halt_reason for r in receipt_list if r.halt_reason), ""
        ),
        implementation=first.implementation,
        dataset_digest=first.dataset_digest,
        approval=first.approval,
    )


__all__ = [
    "OFFLINE_MODEL",
    "PROPOSED_MAX_BUDGET_USD",
    "PROPOSED_MAX_OUTBOUND_ATTEMPTS",
    "PROPOSED_MAX_ATTEMPTS_PER_CASE",
    "PROPOSED_COMPLETION_TOKEN_LIMIT",
    "PROPOSED_MAX_ATTEMPT_COST_USD",
    "PROMPT_TOKEN_BOUND",
    "GENUINE",
    "ADVERSARIAL",
    "RealClock",
    "PricingSchedule",
    "offline_pricing",
    "validated_reserve",
    "EvalCase",
    "CaseObservation",
    "EvaluationReceipt",
    "dataset",
    "genuine_cases",
    "adversarial_cases",
    "operational_cases",
    "offline_synthetic_config",
    "build_routing_policy",
    "build_scripted_mock_transport",
    "run_evaluation",
    "merge_receipts",
]
