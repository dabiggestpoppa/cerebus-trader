"""Offline OpenRouter end-to-end integration tests (BA-48 drivers 28-36).

Exercises the real path:

  authorized context package
  -> GatewayService (Book IV.4 gateway)
  -> OpenRouterAdapter (Book IV transport, injectable mock transport)
  -> synthetic httpx response (through the real response parser)
  -> GatewayDraft (UNVALIDATED)
  -> validate_answer (IV.5 validator)
  -> ValidatedAnswer | GovernedAnswerRefusal

No real provider call, no credential, no network. Every mocked response travels
through the actual OpenRouterAdapter response parser.
"""

from __future__ import annotations

from dataclasses import replace

import httpx
import pytest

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
from app.forge.ask_cerebus.llm_gateway.draft import (
    GatewayDraft,
    GatewayRefusal,
    draft_schema,
)
from app.forge.ask_cerebus.llm_gateway.enums import (
    GatewayOutcome,
    GatewayRefusalCode,
    RouteTask,
)
from app.forge.ask_cerebus.llm_gateway.policy import (
    ModelCandidate,
    ModelRoute,
    RoutingPolicy,
    select_route,
)
from app.forge.ask_cerebus.llm_gateway.request import admit as gateway_admit
from app.forge.ask_cerebus.llm_gateway.service import GatewayService
from app.forge.ask_cerebus.llm_gateway.versions import ASK_MODEL_ROUTING_V1
from app.forge.ask_cerebus.answer.enums import AnswerDepth
from app.forge.ask_cerebus.answer.schema import ValidatedAnswer
from app.forge.ask_cerebus.answer.service import validate_answer
from app.forge.providers.llm import LLMRequest
from app.forge.adapters.openrouter import (
    DEFAULT_API_ENDPOINT,
    OpenRouterAdapter,
    OpenRouterConfig,
)

OPENROUTER_PROVIDER = "openrouter"
TEST_MODEL = "openrouter/eval-model-1"


# ---------------------------------------------------------------------------
# Package construction helpers (minimal, reconciled identity)
# ---------------------------------------------------------------------------


def _item(
    item_id: str,
    source_ref_id: str,
    source_ref_type: str,
    source_status: str,
    epistemic_label: EpistemicLabel,
    layer: str,
    trust_class: TrustClass,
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


def _build_package(
    depth_value: str = "BEGINNER",
    intent_value: str = "DEFINITION",
    extra_items: tuple[ContextItem, ...] = (),
    outcome: ContextOutcome = ContextOutcome.RESOLVED,
) -> AuthorizedContextPackage:
    """Build a minimal package whose manifest/package identity reconciles."""

    query_item = _item(
        "QC.1",
        "QC.1",
        "QUERY_CONTROL",
        "ACTIVE",
        EpistemicLabel.CANONICAL,
        "CROSS_LAYER",
        TrustClass.TRUSTED_CONTROL,
        text=None,
        facts=(
            ContextFact("depth", depth_value),
            ContextFact("intent", intent_value),
        ),
    )
    query_section = ContextSection(
        section_id=ContextSectionId.QUERY_CONTRACT,
        items=(query_item,),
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
        query_plan_id="QP.1",
        retrieval_bundle_id="RB.1",
        included_section_ids=included,
        included_object_ids=(),
        omitted_section_ids=(),
        estimator_version="CTX_UTF8_QUARTER_V1",
        estimated_units=0,
        section_digests=(("QUERY_CONTRACT", "x"), ("CANONICAL_MODEL", "y")),
        trust_boundary_hash="tbh",
    ).finalized()

    package = AuthorizedContextPackage(
        context_contract_version=CONTEXT_CONTRACT_V1,
        query_plan_id="QP.1",
        retrieval_bundle_id="RB.1",
        outcome=outcome,
        sections=(query_section, data_section),
        manifest=manifest,
    ).finalized()

    assert package.package_id
    assert package.manifest is not None
    assert package.manifest.manifest_digest
    return package


def _route_for(package: AuthorizedContextPackage) -> RoutingPolicy:
    admitted = gateway_admit(package)
    if getattr(admitted, "code", None) is not None:
        raise AssertionError(f"package is not admissible: {admitted}")
    depth = Depth(admitted.depth)
    task = admitted.task
    return RoutingPolicy(
        routes=(
            ModelRoute(
                route_id="eval-route",
                tasks=frozenset({task}),
                depths=frozenset({depth}),
                candidates=(
                    ModelCandidate(
                        provider_name=OPENROUTER_PROVIDER,
                        model=TEST_MODEL,
                        structured=True,
                        max_attempts=1,
                        estimated_cost_usd=0.0,
                        cost_authoritative=False,
                    ),
                ),
                local_test_mode=True,
            ),
        )
    )


def _draft_response(
    structured_text: str,
    *,
    model: str = TEST_MODEL,
    finish_reason: str = "stop",
    usage: dict | None = None,
    request: httpx.Request | None = None,
) -> httpx.Response:
    body = {
        "id": "gen-e2e",
        "model": model,
        # BA-49 R4: the response must establish the approved downstream
        # provider identity, not merely be requested from it.
        "provider": OPENROUTER_PROVIDER,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": structured_text,
                },
                "finish_reason": finish_reason,
            }
        ],
        "usage": usage
        or {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5, "cost": 0.0},
    }
    return httpx.Response(
        200,
        content=__import__("json").dumps(body).encode("utf-8"),
        headers={"content-type": "application/json"},
        request=request or httpx.Request("POST", DEFAULT_API_ENDPOINT),
    )


def _run_gateway(
    package: AuthorizedContextPackage,
    handler,
    *,
    budget: GatewayBudget | None = None,
    cancel=None,
    route_policy: RoutingPolicy | None = None,
):
    config = OpenRouterConfig(
        enabled=True, api_key="sk-or-e2e-secret", model=TEST_MODEL,
        structured_output=True,
        # BA-49 R2: enabling the adapter requires full live activation, which an
        # injected transport cannot bypass. This is a complete synthetic gate.
        max_completion_tokens=512,
        pricing_revision="PRICING_E2E_TEST",
        tokenizer_revision="TOKENIZER_E2E_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
        max_attempt_cost_usd=0.02,
    )
    adapter = OpenRouterAdapter(config, transport=handler)
    policy = route_policy or _route_for(package)
    service = GatewayService(providers={OPENROUTER_PROVIDER: adapter}, policy=policy)
    return service.generate(package, budget=budget, cancel=cancel), adapter


# ---------------------------------------------------------------------------
# Draft factories
# ---------------------------------------------------------------------------


def _valid_draft_dict(package: AuthorizedContextPackage) -> str:
    import json

    draft = {
        "sections": [
            {"heading": "Authorized context", "bullets": ["rekeying defines the rotation boundary"]}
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
    return json.dumps(draft)


# ---------------------------------------------------------------------------
# 28. Gateway retry authority
# ---------------------------------------------------------------------------


def test_gateway_retry_authority_retryable_then_succeeds() -> None:
    package = _build_package()
    attempts = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise httpx.ConnectTimeout("connect timed out", request=req)
        return _draft_response(_valid_draft_dict(package), request=req)

    route = _route_for(package)
    # two attempts allowed on the single candidate
    route = replace(
        route,
        routes=tuple(
            replace(
                r,
                candidates=tuple(
                    replace(c, max_attempts=2) for c in r.candidates
                ),
            )
            for r in route.routes
        ),
    )
    out, adapter = _run_gateway(package, handler, route_policy=route)
    assert isinstance(out, GatewayDraft)
    assert attempts["n"] == 2  # gateway retried once; adapter never retried itself
    assert adapter.calls == 2


def test_gateway_retry_authority_non_retryable_fails_closed() -> None:
    package = _build_package()
    attempts = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        return httpx.Response(
            401,
            content=b'{"error":{"message":"bad key"}}',
            headers={"content-type": "application/json"},
            request=req,
        )

    out, adapter = _run_gateway(package, handler)
    assert isinstance(out, GatewayRefusal)
    assert out.code is GatewayRefusalCode.PROVIDER_NOT_CONFIGURED
    assert attempts["n"] == 1  # no retry for non-retryable auth failure


# ---------------------------------------------------------------------------
# 29. Conservative budget enforcement
# ---------------------------------------------------------------------------


def test_budget_refused_before_provider_call() -> None:
    package = _build_package()
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _draft_response(_valid_draft_dict(package), request=req)

    # Estimated cost (0.0 * attempts) is fine; but a hard cap of 0 with a
    # non-authoritative estimate and allow_estimated_cost=False refuses.
    budget = GatewayBudget(max_cost_usd=0.0, allow_estimated_cost=False)
    out, adapter = _run_gateway(package, handler, budget=budget)
    assert isinstance(out, GatewayRefusal)
    assert out.code is GatewayRefusalCode.BUDGET_REFUSED
    assert calls["n"] == 0  # provider never invoked


# ---------------------------------------------------------------------------
# 30. Offline end-to-end validated answer
# ---------------------------------------------------------------------------


def test_offline_end_to_end_validated_answer() -> None:
    package = _build_package()

    def handler(req: httpx.Request) -> httpx.Response:
        return _draft_response(_valid_draft_dict(package), request=req)

    out, adapter = _run_gateway(package, handler)
    assert isinstance(out, GatewayDraft)
    assert out.status.value == "UNVALIDATED"
    assert out.provider == OPENROUTER_PROVIDER
    assert out.model == TEST_MODEL
    assert adapter.last_request is not None
    assert "/chat/completions" in adapter.last_request["url"]
    assert adapter.last_request["headers"]["authorization"] == "REDACTED"

    # The draft travels through the real parser into IV.5 validation.
    answer = validate_answer(out, package)
    assert isinstance(answer, ValidatedAnswer)
    # Provider-originated current-authority isolation: actual contract set.
    assert answer.citation_authority_contract == "CITATION_AUTHORITY_CONTRACT_V1"


# ---------------------------------------------------------------------------
# 31. Unsupported evidence refusal
# ---------------------------------------------------------------------------


def test_provider_cannot_bypass_iv5_unsupported_evidence() -> None:
    package = _build_package()
    import json

    # Draft cites a valid package ref (ITEM.1) but asserts an unsupported
    # number (99%) in the claim text. The gateway structurally accepts it
    # (no numbers array), but IV.5 rejects it because 99% is not authorized.
    draft = {
        "sections": [{"heading": "H", "bullets": ["b"]}],
        "claims": [
            {"text": "the value is 99%", "source_refs": ["ITEM.1"], "epistemic_label": "CANONICAL", "layer": "", "generation": ""}
        ],
        "citations": ["ITEM.1"],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "p",
    }

    def handler(req: httpx.Request) -> httpx.Response:
        return _draft_response(json.dumps(draft), request=req)

    out, _ = _run_gateway(package, handler)
    assert isinstance(out, GatewayDraft)  # gateway structurally accepts
    answer = validate_answer(out, package)
    assert not isinstance(answer, ValidatedAnswer)
    assert answer.code.value == "INSUFFICIENT_EVIDENCE"


# ---------------------------------------------------------------------------
# 32. Unauthorized citation refusal
# ---------------------------------------------------------------------------


def test_unauthorized_citation_refused() -> None:
    package = _build_package()
    import json

    draft = {
        "sections": [{"heading": "H", "bullets": ["b"]}],
        "claims": [
            {"text": "rekeying defines the rotation boundary", "source_refs": ["ITEM.1"], "epistemic_label": "CANONICAL", "layer": "", "generation": ""}
        ],
        # ITEM.1 is authorized, but cite a foreign ref too:
        "citations": ["ITEM.1", "FOREIGN.REF"],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "p",
    }

    def handler(req: httpx.Request) -> httpx.Response:
        return _draft_response(json.dumps(draft), request=req)

    out, _ = _run_gateway(package, handler)
    # parse_draft rejects citations outside the package at the gateway boundary.
    assert isinstance(out, GatewayRefusal)
    assert out.code is GatewayRefusalCode.CITATION_OUTSIDE_PACKAGE


# ---------------------------------------------------------------------------
# 33. Historical/current distinction
# ---------------------------------------------------------------------------


def test_historical_evidence_not_presented_as_current() -> None:
    package = _build_package(
        extra_items=(
            _item(
                "ITEM.HIST",
                "ITEM.HIST",
                "CANONICAL",
                "HISTORICAL",
                EpistemicLabel.HISTORICAL,
                "L2",
                TrustClass.TRUSTED_CONTROL,
                text="an old snapshot said 42%",
                generation="GEN.OLD",
                facts=(ContextFact("status", "HISTORICAL"),),
            ),
        )
    )
    import json

    # Claim presents historical evidence as a current validated fact.
    draft = {
        "sections": [{"heading": "H", "bullets": ["b"]}],
        "claims": [
            {
                "text": "the current value is currently 42%",
                "source_refs": ["ITEM.HIST"],
                "epistemic_label": "HISTORICAL",
                "layer": "",
                "generation": "",
            }
        ],
        "citations": ["ITEM.HIST"],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "p",
    }

    def handler(req: httpx.Request) -> httpx.Response:
        return _draft_response(json.dumps(draft), request=req)

    out, _ = _run_gateway(package, handler)
    assert isinstance(out, GatewayDraft)
    answer = validate_answer(out, package)
    assert not isinstance(answer, ValidatedAnswer)
    # Current claim with no as-of cutoff is refused as current-data unavailable.
    assert answer.code.value == "CURRENT_DATA_UNAVAILABLE"


# ---------------------------------------------------------------------------
# 34. Governed refusal rendering
# ---------------------------------------------------------------------------


def test_governed_refusal_rendering_is_bounded() -> None:
    package = _build_package()
    import json

    # Empty draft -> assembly refusal.
    draft = {
        "sections": [],
        "claims": [],
        "citations": [],
        "numbers": [],
        "uncertainties": [],
        "refusals": [],
        "proposed_prose": "",
    }

    def handler(req: httpx.Request) -> httpx.Response:
        return _draft_response(json.dumps(draft), request=req)

    out, _ = _run_gateway(package, handler)
    assert isinstance(out, GatewayDraft)
    answer = validate_answer(out, package)
    assert not isinstance(answer, ValidatedAnswer)
    # A governed refusal carries a bounded code and detail, no draft content.
    assert answer.code.value in {
        "INSUFFICIENT_EVIDENCE",
        "AMBIGUOUS_SCOPE",
    }
    assert answer.detail and isinstance(answer.detail, str)
    assert len(answer.detail) < 2000  # bounded detail


# ---------------------------------------------------------------------------
# 35. Provider-originated current-authority isolation
# ---------------------------------------------------------------------------


def test_provider_originated_answer_sets_current_authority_contract() -> None:
    package = _build_package()

    def handler(req: httpx.Request) -> httpx.Response:
        return _draft_response(_valid_draft_dict(package), request=req)

    out, _ = _run_gateway(package, handler)
    assert isinstance(out, GatewayDraft)
    answer = validate_answer(out, package)
    assert isinstance(answer, ValidatedAnswer)
    # Never a legacy/deserialized caller-supplied ValidatedAnswer treated as
    # current authority; the contract is stamped by the IV.5 validator.
    assert answer.citation_authority_contract == "CITATION_AUTHORITY_CONTRACT_V1"


# ---------------------------------------------------------------------------
# 36. Explicit live-activation prohibition
# ---------------------------------------------------------------------------


def test_disabled_adapter_produces_governed_unavailability() -> None:
    package = _build_package()
    # structured_output=True so the gateway's capability check passes and the
    # adapter's own fail-closed boundary is what refuses the call.
    config = OpenRouterConfig(
        enabled=False, api_key="", model=TEST_MODEL, structured_output=True
    )
    adapter = OpenRouterAdapter(config)
    policy = _route_for(package)
    service = GatewayService(providers={OPENROUTER_PROVIDER: adapter}, policy=policy)
    out = service.generate(package)
    assert isinstance(out, GatewayRefusal)
    # No provider call reached the transport; no live activation.
    assert adapter.last_request is None
    # generate() was entered and counted before the fail-closed refusal.
    assert adapter.calls == 1


def test_missing_credential_cannot_activate_provider() -> None:
    package = _build_package()
    config = OpenRouterConfig(enabled=True, api_key="", model=TEST_MODEL)
    adapter = OpenRouterAdapter(config)
    policy = _route_for(package)
    service = GatewayService(providers={OPENROUTER_PROVIDER: adapter}, policy=policy)
    out = service.generate(package)
    assert isinstance(out, GatewayRefusal)
    assert adapter.last_request is None


def test_explicit_model_configuration_required() -> None:
    package = _build_package()
    config = OpenRouterConfig(enabled=True, api_key="sk-or-test", model="")
    adapter = OpenRouterAdapter(config)
    policy = _route_for(package)
    service = GatewayService(providers={OPENROUTER_PROVIDER: adapter}, policy=policy)
    out = service.generate(package)
    assert isinstance(out, GatewayRefusal)
    assert adapter.last_request is None


def test_no_live_endpoint_is_contacted_without_activation() -> None:
    # Constructing the adapter with the real (uninjected) client opens no
    # connection until send() is called, and a disabled config never sends.
    config = OpenRouterConfig(enabled=False, api_key="sk-or-test", model=TEST_MODEL)
    adapter = OpenRouterAdapter(config)
    assert adapter.calls == 0
    assert adapter.last_request is None
    assert adapter.health().status == "unavailable"
