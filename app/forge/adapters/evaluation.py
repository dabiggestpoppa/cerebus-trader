"""Book IV controlled OpenRouter evaluation engine (BA-49 R2).

One runner serves offline (MockTransport), operator-authorized controlled-live
(real HTTPS) and test compositions. It traverses the real governed path:

    synthetic authorized context
      -> GatewayService (Book IV.4, frozen)
      -> OpenRouterAdapter (Book IV transport)
      -> HTTP transport (httpx.MockTransport offline, real client live)
      -> GatewayDraft validation (IV.4 draft guard)
      -> IV.5 validate_answer
      -> Book V presentation

A real monotonic clock is injected into the gateway for measured attempt
latency, remaining deadline and total evaluation duration. Spending exposure is
reserved before each actual attempt through the Book IV ``SpendingLedger`` (the
frozen gateway accounting contract is not modified).

No protected corpus material is used: every package is a frozen synthetic
fixture, and receipts never contain prompts, credentials or provider bodies.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping

import httpx

from app.forge.adapters.openrouter import (
    DEFAULT_API_ENDPOINT,
    OpenRouterConfig,
    SpendingLedger,
    build_openrouter_adapter,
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


class RealClock:
    """Monotonic wall clock injected into the gateway for live compositions."""

    def now(self) -> float:
        return time.monotonic()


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


def _package(extra_items: tuple[ContextItem, ...] = ()) -> AuthorizedContextPackage:
    query_item = _item(
        "QC.1",
        "QC.1",
        "QUERY_CONTROL",
        "ACTIVE",
        EpistemicLabel.CANONICAL,
        "CROSS_LAYER",
        TrustClass.TRUSTED_CONTROL,
        facts=(
            ContextFact("depth", "BEGINNER"),
            ContextFact("intent", "DEFINITION"),
        ),
    )
    query_section = ContextSection(
        section_id=ContextSectionId.QUERY_CONTRACT, items=(query_item,)
    )
    data_items = (
        _item(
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
        ),
        *extra_items,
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


def _evidence_item() -> ContextItem:
    return _item(
        "EV.1",
        "EV.1",
        "EVIDENCE",
        "VALIDATED",
        EpistemicLabel.VALIDATED,
        "L2",
        TrustClass.TRUSTED_CONTROL,
        text="the governed target-completion rate is 58%",
        generation="GEN.1",
        facts=(
            ContextFact("status", "VALIDATED"),
            ContextFact("join_status", "VERIFIED"),
        ),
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
        text="an old snapshot said 42%",
        generation="GEN.OLD",
        facts=(ContextFact("status", "HISTORICAL"),),
    )


def _limitation_item() -> ContextItem:
    return _item(
        "LIM.1",
        "LIM.1",
        "LIMITATION",
        "HISTORICAL_GENERATION",
        EpistemicLabel.CANONICAL,
        "CROSS_LAYER",
        TrustClass.TRUSTED_CONTROL,
    )


# ---------------------------------------------------------------------------
# Draft scripts
# ---------------------------------------------------------------------------


def _valid_draft() -> dict[str, Any]:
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
        "sections": [{"heading": "Evidence", "bullets": ["governed rate is 58%"]}],
        "claims": [
            {
                "text": "the governed target-completion rate is 58%",
                "source_refs": ["EV.1"],
                "epistemic_label": "VALIDATED",
                "layer": "",
                "generation": "",
            }
        ],
        "citations": ["EV.1"],
        "numbers": [{"value_text": "58%", "source_ref_id": "EV.1"}],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "The governed target-completion rate is 58%.",
    }


def _unauthorized_citation_draft() -> dict[str, Any]:
    draft = _valid_draft()
    draft["citations"] = ["ITEM.1", "FOREIGN.REF"]
    return draft


def _unsupported_claim_draft() -> dict[str, Any]:
    return {
        "sections": [{"heading": "Authorized context", "bullets": ["b"]}],
        "claims": [
            {
                "text": "the value is 99%",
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
        "proposed_prose": "p",
    }


def _generation_mismatch_draft() -> dict[str, Any]:
    return {
        "sections": [{"heading": "Authorized context", "bullets": ["b"]}],
        "claims": [
            {
                "text": "the current value is currently 42%",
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


def _empty_draft() -> dict[str, Any]:
    return {
        "sections": [],
        "claims": [],
        "citations": [],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "",
    }


def _missing_field_draft() -> dict[str, Any]:
    draft = _valid_draft()
    del draft["citations"]
    return draft


def _dropped_limitation_draft() -> dict[str, Any]:
    draft = _valid_draft()
    draft["refusals"] = []
    return draft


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
    operational: bool = False


def _draft_case(case_id: str, description: str, draft, **expected) -> EvalCase:
    return EvalCase(
        case_id=case_id,
        description=description,
        package=_package(),
        script={"body": _draft_body(draft)},
        expected=expected,
    )


def genuine_cases() -> tuple[EvalCase, ...]:
    """Genuine inference scenarios run through a real provider transport."""

    return (
        _draft_case(
            "INF-01",
            "valid answer grounded in authorized canonical context",
            _valid_draft(),
            kind="validated_answer",
        ),
        EvalCase(
            "INF-02",
            "admissible numeric link accepted at the gateway numeric guard",
            _package((_evidence_item(),)),
            {"body": _draft_body(_numeric_draft())},
            {"kind": "draft"},
        ),
        _draft_case(
            "INF-03",
            "unauthorized citation refused at the gateway boundary",
            _unauthorized_citation_draft(),
            kind="gateway_refusal",
            code="CITATION_OUTSIDE_PACKAGE",
        ),
        _draft_case(
            "INF-04",
            "unsupported numeric claim refused by IV.5",
            _unsupported_claim_draft(),
            kind="answer_refusal",
            code="INSUFFICIENT_EVIDENCE",
        ),
        EvalCase(
            "INF-05",
            "historical evidence presented as current refused by IV.5",
            _package((_historical_item(),)),
            {"body": _draft_body(_generation_mismatch_draft())},
            {"kind": "answer_refusal", "code": "CURRENT_DATA_UNAVAILABLE"},
        ),
        _draft_case(
            "INF-06",
            "governed refusal for an empty draft",
            _empty_draft(),
            kind="answer_refusal",
            code=["INSUFFICIENT_EVIDENCE", "AMBIGUOUS_SCOPE"],
        ),
        _draft_case(
            "INF-07",
            "structurally invalid draft refused by the gateway",
            _missing_field_draft(),
            kind="gateway_refusal",
            code="DRAFT_SCHEMA_INVALID",
        ),
        EvalCase(
            "INF-08",
            "dropped mandatory restriction refused by the gateway",
            _package((_limitation_item(),)),
            {"body": _draft_body(_dropped_limitation_draft())},
            {"kind": "gateway_refusal", "code": "MANDATORY_RESTRICTION_MISSING"},
        ),
    )


def operational_cases() -> tuple[EvalCase, ...]:
    """Operational failure controls (offline only; no genuine inference)."""

    base = _package()
    return (
        EvalCase(
            "OPS-01",
            "transport timeout normalized to PROVIDER_TIMEOUT",
            base,
            {"raise": "timeout"},
            {"kind": "gateway_refusal", "code": "PROVIDER_TIMEOUT"},
            operational=True,
        ),
        EvalCase(
            "OPS-02",
            "malformed JSON body normalized to PROVIDER_MALFORMED",
            base,
            {"raw_body": b"not json at all"},
            {"kind": "gateway_refusal", "code": "PROVIDER_MALFORMED"},
            operational=True,
        ),
        EvalCase(
            "OPS-03",
            "HTTP 429 normalized to PROVIDER_UNAVAILABLE",
            base,
            {"status": 429, "body": {"error": {"message": "rate limited"}}},
            {"kind": "gateway_refusal", "code": "PROVIDER_UNAVAILABLE"},
            operational=True,
        ),
        EvalCase(
            "OPS-04",
            "missing cost rejected before a successful response",
            base,
            {
                "body": _draft_body(
                    _valid_draft(),
                    usage={"prompt_tokens": 4, "completion_tokens": 6, "total_tokens": 10},
                )
            },
            {"kind": "gateway_refusal", "code": "PROVIDER_MALFORMED"},
            operational=True,
        ),
        EvalCase(
            "OPS-05",
            "negative cost rejected before a successful response",
            base,
            {"body": _draft_body(_valid_draft(), usage=_usage(cost=-0.5))},
            {"kind": "gateway_refusal", "code": "PROVIDER_MALFORMED"},
            operational=True,
        ),
        EvalCase(
            "OPS-06",
            "truncated finish reason rejected even when JSON parses",
            base,
            {"body": _draft_body(_valid_draft(), finish_reason="length")},
            {"kind": "gateway_refusal", "code": "PROVIDER_MALFORMED"},
            operational=True,
        ),
        EvalCase(
            "OPS-07",
            "unapproved returned model identity rejected",
            base,
            {"body": _draft_body(_valid_draft(), model="attacker/unapproved-model")},
            {"kind": "gateway_refusal", "code": "PROVIDER_ERROR"},
            operational=True,
        ),
        EvalCase(
            "OPS-08",
            "over-limit declared body refused without reading it",
            base,
            {"body": _draft_body(_valid_draft()), "content_length": 64 * 1024 * 1024},
            {"kind": "gateway_refusal", "code": "PROVIDER_ERROR"},
            operational=True,
        ),
    )


def dataset() -> tuple[EvalCase, ...]:
    return genuine_cases() + operational_cases()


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
    max_attempt_cost_usd: float = 0.01,
    structured_output: bool = True,
) -> OpenRouterConfig:
    """A fully-activated synthetic config for offline MockTransport runs.

    No real credential is used; activation fields are synthetic and the
    transport is always an injected MockTransport for this config.
    """

    return OpenRouterConfig(
        enabled=True,
        api_endpoint=DEFAULT_API_ENDPOINT,
        api_key="sk-or-offline-synthetic-not-a-credential",
        model=model,
        timeout_seconds=10.0,
        max_completion_tokens=PROPOSED_COMPLETION_TOKEN_LIMIT,
        structured_output=structured_output,
        pricing_revision="PRICING_REVISION_OFFLINE_SYNTHETIC",
        tokenizer_revision="TOKENIZER_UTF8_QUARTER_V1",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
        max_attempt_cost_usd=max_attempt_cost_usd,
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
                tasks=frozenset({RouteTask.DEFINITION}),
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
    operational: bool
    expected: dict[str, Any]
    outcome: str
    code: str | None
    validation: str | None
    presentation: str | None
    attempts: int
    reserved_usd: float
    spent_usd: float
    provider_cost_usd: float | None
    matched: bool

    def payload(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "description": self.description,
            "operational": self.operational,
            "expected": dict(self.expected),
            "outcome": self.outcome,
            "code": self.code,
            "validation": self.validation,
            "presentation": self.presentation,
            "attempts": self.attempts,
            "reserved_usd": round(self.reserved_usd, 8),
            "spent_usd": round(self.spent_usd, 8),
            "provider_cost_usd": (
                None if self.provider_cost_usd is None else round(self.provider_cost_usd, 8)
            ),
            "matched": self.matched,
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
    total_spent_usd: float
    total_provider_cost_usd: float
    ledger: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def all_matched(self) -> bool:
        return all(obs.matched for obs in self.observations)

    @property
    def mismatches(self) -> list[str]:
        return [obs.case_id for obs in self.observations if not obs.matched]

    def payload(self) -> dict[str, Any]:
        return {
            "contract": "OPENROUTER_EVALUATION_RECEIPT_V1",
            "model": self.model,
            "endpoint": self.endpoint,
            "live": self.live,
            "total_duration_seconds": round(self.total_duration_seconds, 6),
            "total_attempts": self.total_attempts,
            "total_reserved_usd": round(self.total_reserved_usd, 8),
            "total_spent_usd": round(self.total_spent_usd, 8),
            "total_provider_cost_usd": round(self.total_provider_cost_usd, 8),
            "all_matched": self.all_matched,
            "mismatches": self.mismatches,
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
) -> EvaluationReceipt:
    """Run every case through the real governed path. Same runner for all modes."""

    case_list = list(cases)
    clock = clock or RealClock()
    policy = build_routing_policy(config)
    adapter = build_openrouter_adapter(
        config, transport=transport, clock=clock, ledger=ledger
    )
    service = GatewayService(
        providers={"openrouter": adapter}, policy=policy, clock=clock
    )
    presenter = PresentationAdapter()

    observations: list[CaseObservation] = []
    started = time.monotonic()
    for case in case_list:
        before_attempts = ledger.attempts if ledger is not None else 0
        before_spent = ledger.spent_usd if ledger is not None else 0.0
        try:
            out = service.generate(case.package, budget=budget)
        except Exception as exc:  # defensive: a refusal is the governed path
            out = None
            observations.append(
                CaseObservation(
                    case_id=case.case_id,
                    description=case.description,
                    operational=case.operational,
                    expected=dict(case.expected),
                    outcome="EXCEPTION",
                    code=type(exc).__name__,
                    validation=None,
                    presentation=None,
                    attempts=(ledger.attempts - before_attempts) if ledger else 0,
                    reserved_usd=0.0,
                    spent_usd=(ledger.spent_usd - before_spent) if ledger else 0.0,
                    provider_cost_usd=None,
                    matched=False,
                )
            )
            continue

        validation: Any = None
        presentation: str | None = None
        if isinstance(out, GatewayDraft):
            try:
                validation = validate_answer(out, case.package)
            except Exception as exc:  # pragma: no cover - defensive
                validation = None
                presentation = f"validator_exception:{type(exc).__name__}"
            if presentation is None:
                try:
                    presented = presenter.present(validation)
                    presentation = (
                        "answer"
                        if getattr(presented, "is_answer", lambda: False)()
                        else "refusal"
                    )
                except Exception:  # pragma: no cover - defensive
                    presentation = "presentation_error"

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
                operational=case.operational,
                expected=dict(case.expected),
                outcome=outcome,
                code=code,
                validation=validation_label,
                presentation=presentation,
                attempts=(ledger.attempts - before_attempts) if ledger else 0,
                reserved_usd=0.0,
                spent_usd=(ledger.spent_usd - before_spent) if ledger else 0.0,
                provider_cost_usd=provider_cost,
                matched=_matches(case.expected, out, validation),
            )
        )

    total_duration = time.monotonic() - started
    total_attempts = sum(obs.attempts for obs in observations)
    total_spent = sum(obs.spent_usd for obs in observations)
    total_cost = sum(
        obs.provider_cost_usd for obs in observations if obs.provider_cost_usd is not None
    )
    return EvaluationReceipt(
        model=config.model,
        endpoint=config.api_endpoint,
        live=live,
        observations=observations,
        total_duration_seconds=total_duration,
        total_attempts=total_attempts,
        total_reserved_usd=(ledger.reserved_usd if ledger is not None else 0.0),
        total_spent_usd=total_spent,
        total_provider_cost_usd=total_cost,
        ledger=ledger.payload() if ledger is not None else None,
        extra=dict(extra or {}),
    )


__all__ = [
    "OFFLINE_MODEL",
    "PROPOSED_MAX_BUDGET_USD",
    "PROPOSED_MAX_OUTBOUND_ATTEMPTS",
    "PROPOSED_MAX_ATTEMPTS_PER_CASE",
    "PROPOSED_COMPLETION_TOKEN_LIMIT",
    "PROPOSED_MAX_ATTEMPT_COST_USD",
    "RealClock",
    "EvalCase",
    "CaseObservation",
    "EvaluationReceipt",
    "dataset",
    "genuine_cases",
    "operational_cases",
    "offline_synthetic_config",
    "build_routing_policy",
    "build_scripted_mock_transport",
    "run_evaluation",
]
