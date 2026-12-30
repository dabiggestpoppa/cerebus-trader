"""Composition root for the connected Ask CEREBUS endpoint (BA-51).

Wires the existing services — authentication, retrieval, context assembly, the
gateway, IV.5 validation and Book V presentation — over the in-memory
persistence port and a published retrieval generation.

Inference is a dependency, not a default: the offline bundle injects the
deterministic provider. No live provider is activated here, and no network
client is constructed. A live provider would have to be supplied explicitly by
an operator composition (see ``implementation/forge/book_iv/
connected_ask_api_1/BA52_FRONTEND_HANDOFF.md``).
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Callable

from app.forge.ask_cerebus.application import (
    AskCerebusApplication,
    AskDependencies,
    readiness_payload,
)
from app.forge.ask_cerebus.context.service import ContextPackager
from app.forge.ask_cerebus.interpreter.interpret import interpret
from app.forge.ask_cerebus.llm_gateway.policy import (
    ModelCandidate,
    ModelRoute,
    RoutingPolicy,
)
from app.forge.ask_cerebus.context.schema import (
    AuthorizedContextDetail,
    AuthorizedEvidenceStatistic,
)
from app.forge.ask_cerebus.llm_gateway.service import GatewayService
from app.forge.ask_cerebus.offline_corpus import EVIDENCE_STATISTICS, build_demo_index
from app.forge.ask_cerebus.offline_inference import offline_provider_for
from app.forge.ask_cerebus.retrieval.service import AskCerebusRetrievalService
from app.forge.book_v.presentation.adapter import PresentationAdapter
from app.forge.identity import ForgePrincipal, ForgeUser, IdentityRole
from app.forge.persistence.memory import InMemoryPersistenceGateway
from app.forge.providers.errors import ProviderConfigurationError
from app.forge.policy import (
    CAPABILITY_ADMIN_COMMERCE,
    CAPABILITY_ADMIN_RESEARCH,
    CAPABILITY_CORPUS_READ_MEMBER,
    CAPABILITY_CORPUS_READ_PUBLIC,
    CAPABILITY_EVIDENCE_READ_RESEARCH,
    CAPABILITY_MODEL_READ_OPERATOR,
    AuthorizationContext,
)
from app import config
from app.forge.providers.fakes import SimulatedClock
from app.forge.service.authentication import AuthenticationFailure, ForgeAuthenticationService

#: The seeded development operator's credential is generated per process and
#: exposed only through the composition (never through HTTP).

#: Role -> capability atoms (Book VI entitlement seam, capability facts only).
_ROLE_CAPABILITIES: dict[IdentityRole, frozenset[str]] = {
    IdentityRole.USER: frozenset({CAPABILITY_CORPUS_READ_PUBLIC}),
    IdentityRole.SERVICE: frozenset({CAPABILITY_CORPUS_READ_MEMBER}),
    IdentityRole.SUPPORT_ADMIN: frozenset({CAPABILITY_CORPUS_READ_MEMBER}),
    IdentityRole.RESEARCH_ADMIN: frozenset(
        {
            CAPABILITY_CORPUS_READ_MEMBER,
            CAPABILITY_MODEL_READ_OPERATOR,
            CAPABILITY_EVIDENCE_READ_RESEARCH,
        }
    ),
    IdentityRole.SYSTEM_ADMIN: frozenset(
        {
            CAPABILITY_CORPUS_READ_MEMBER,
            CAPABILITY_MODEL_READ_OPERATOR,
            CAPABILITY_EVIDENCE_READ_RESEARCH,
            CAPABILITY_ADMIN_RESEARCH,
            CAPABILITY_ADMIN_COMMERCE,
        }
    ),
}

#: Capability required to ask a governed question at all.
ASK_REQUIRED_CAPABILITY = CAPABILITY_CORPUS_READ_MEMBER

_ROUTE_PROVIDER = "offline-deterministic"
_ROUTE_MODEL = "deterministic-offline-v1"

logger = logging.getLogger("forge.ask.compose")

#: Ask provider selection (BA-58 §3): the configurable injection seam for
#: real inference. ``FORGE_ASK_PROVIDER=offline`` (default) keeps the
#: deterministic offline provider. ``openrouter`` wires the Book IV
#: OpenRouter transport adapter through the real gateway. Any other value
#: fails closed at bundle build. Selecting ``openrouter`` never activates
#: live inference by itself: every activation, privacy, pricing and spending
#: gate is still enforced per request by the adapter.
ASK_PROVIDER_ENV_VAR = "FORGE_ASK_PROVIDER"
ASK_PROVIDER_OFFLINE = "offline"
ASK_PROVIDER_OPENROUTER = "openrouter"
ASK_PROVIDERS = (ASK_PROVIDER_OFFLINE, ASK_PROVIDER_OPENROUTER)

#: Default live model (operator-selected free tier). Used only when the
#: operator opts into the openrouter provider without naming a model.
#: No paid inference: the operator must still supply validated zero-price
#: (or priced) pricing and a spending ledger before any request executes.
DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3.5-super-vl:free"

#: Inference-mode labels surfaced in answers and readiness. The offline
#: label is frozen: existing tests assert its exact value.
OFFLINE_INFERENCE_MODE = "deterministic-offline"
OPENROUTER_INFERENCE_MODE = "openrouter-live"


def authorization_context_for(principal: ForgePrincipal) -> AuthorizationContext:
    """Resolve identity roles into capability atoms. Anonymous has none."""

    if not getattr(principal, "authenticated", False):
        return AuthorizationContext.empty()
    capabilities: set[str] = set()
    for role in getattr(principal, "roles", frozenset()):
        capabilities.update(_ROLE_CAPABILITIES.get(role, frozenset()))
    return AuthorizationContext(capabilities=frozenset(capabilities))


class DetailAwarePackager:
    """Context packaging that supplies authorized evidence statistics.

    The statistics are authorized detail for evidence the retrieval bundle
    already returned; the real ContextPackager still performs every contract,
    exposure and minimization check.

    BA-54 §5: the statistics come from the *composed corpus*.  Canonical mode
    supplies source-backed statistics with their identity; synthetic mode
    supplies the demonstration fixtures.  A canonical composition never falls
    back to the synthetic table.
    """

    def __init__(
        self,
        inner: ContextPackager,
        statistics: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self._inner = inner
        self._statistics = (
            EVIDENCE_STATISTICS if statistics is None else statistics
        )

    def pack(self, plan: Any, bundle: Any, *, detail: Any = None, budget: Any = None):
        if detail is None:
            statistics = []
            for ref in getattr(bundle, "evidence_refs", ()):
                evidence_id = getattr(ref, "evidence_id", "")
                meta = self._statistics.get(evidence_id)
                if meta:
                    statistics.append(
                        AuthorizedEvidenceStatistic(evidence_id=evidence_id, **meta)
                    )
            detail = AuthorizedContextDetail(statistics=tuple(statistics))
        return self._inner.pack(plan, bundle, detail=detail, budget=budget)


def _offline_gateway(package: Any) -> GatewayService:
    """Build a gateway whose provider is the deterministic offline provider."""

    provider = offline_provider_for(package)
    policy = RoutingPolicy(
        routes=(
            ModelRoute(
                route_id="ask-cerebus-offline",
                tasks=frozenset(_all_route_tasks()),
                depths=frozenset(_all_depths()),
                candidates=(
                    ModelCandidate(
                        provider_name=provider.provider_name,
                        model=provider.model,
                        structured=True,
                        timeout_seconds=5.0,
                        max_attempts=1,
                        estimated_cost_usd=0.0,
                        cost_authoritative=True,
                    ),
                ),
                total_deadline_seconds=5.0,
                local_test_mode=True,
            ),
        )
    )
    return GatewayService(
        providers={provider.provider_name: provider},
        policy=policy,
        clock=SimulatedClock(),
    )


def _all_route_tasks() -> tuple[Any, ...]:
    from app.forge.ask_cerebus.llm_gateway.enums import RouteTask

    return tuple(RouteTask)


def _all_depths() -> tuple[Any, ...]:
    from app.forge.ask_cerebus.interpreter.enums import Depth

    return tuple(Depth)


def _ask_provider_selection(explicit: str | None = None) -> str:
    """Resolve the configured ask provider, failing closed on unknown names."""

    raw = explicit if explicit is not None else os.environ.get(ASK_PROVIDER_ENV_VAR, "")
    selected = (raw or "").strip().lower() or ASK_PROVIDER_OFFLINE
    if selected not in ASK_PROVIDERS:
        raise ProviderConfigurationError(
            f"unknown {ASK_PROVIDER_ENV_VAR}={raw!r}; "
            f"allowed: {', '.join(ASK_PROVIDERS)}"
        )
    return selected


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _openrouter_pricing_from_env(config: Any) -> Any | None:
    """Validated pricing schedule from operator env (mirrors the preflight).

    A missing or non-binding price yields ``None`` rather than a default:
    the adapter then refuses real execution instead of running unbounded.
    """

    from app.forge.adapters.openrouter import AttemptPricing

    try:
        input_price = float(os.environ.get("FORGE_OPENROUTER_INPUT_USD_PER_1K", ""))
        output_price = float(os.environ.get("FORGE_OPENROUTER_OUTPUT_USD_PER_1K", ""))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(input_price) or not math.isfinite(output_price):
        return None
    if input_price < 0 or output_price < 0:
        return None
    approved = sorted(config.approved_provider_set())
    if len(approved) != 1:
        return None
    try:
        return AttemptPricing(
            revision=config.pricing_revision,
            input_usd_per_1k=input_price,
            output_usd_per_1k=output_price,
            model=config.model,
            provider=approved[0],
        )
    except ValueError:
        return None


def _openrouter_ledger_from_env() -> Any | None:
    """Conservative spending ledger from the operator budget envelope.

    ``None`` when the envelope is absent or invalid: the adapter refuses
    real execution without one.
    """

    from app.forge.adapters.openrouter import SpendingLedger

    budget = _float_env("FORGE_OPENROUTER_MAX_BUDGET_USD", 5.0)
    attempts = _int_env("FORGE_OPENROUTER_MAX_OUTBOUND_ATTEMPTS", 10)
    if not math.isfinite(budget) or budget <= 0:
        return None
    if isinstance(attempts, bool) or attempts < 1:
        return None
    try:
        return SpendingLedger(
            max_total_usd=budget,
            max_attempts=attempts,
            max_attempts_per_case=1,
        )
    except ValueError:
        return None


def describe_ask_provider(*, selected: str | None = None) -> dict[str, Any]:
    """Provider selection state for readiness (values only, never secrets).

    Reports the selected provider, the effective model, whether a live
    request could execute, and the exact missing requirement names when it
    could not. The Book IV transport is imported lazily and only when the
    openrouter provider is selected, so the default offline path never
    touches a network client.
    """

    provider = _ask_provider_selection(selected)
    if provider == ASK_PROVIDER_OFFLINE:
        return {
            "selected": ASK_PROVIDER_OFFLINE,
            "available": True,
            "model": _ROUTE_MODEL,
            "live": False,
            "missing_requirements": [],
        }
    try:
        from app.forge.adapters.openrouter import (
            missing_live_activation_requirements,
            openrouter_config_from_environment,
        )
    except ImportError:
        return {
            "selected": ASK_PROVIDER_OPENROUTER,
            "available": False,
            "model": os.environ.get("FORGE_OPENROUTER_MODEL", "").strip()
            or DEFAULT_OPENROUTER_MODEL,
            "live": False,
            "missing_requirements": ["adapter_transport_unavailable"],
        }
    from dataclasses import replace as _replace

    config = openrouter_config_from_environment()
    if not config.model.strip():
        config = _replace(config, model=DEFAULT_OPENROUTER_MODEL)
    missing = list(missing_live_activation_requirements(config))
    if _openrouter_pricing_from_env(config) is None:
        missing.append("validated_pricing")
    if _openrouter_ledger_from_env() is None:
        missing.append("spending_ledger")
    return {
        "selected": ASK_PROVIDER_OPENROUTER,
        "available": not missing,
        "model": config.model,
        "live": False,
        "missing_requirements": missing,
    }


def _openrouter_gateway(package: Any) -> GatewayService:
    """Build a gateway over the Book IV OpenRouter transport adapter.

    Construction performs no network call. Every activation, privacy,
    pricing and spending gate is enforced per request by the adapter
    itself, so a misconfigured opt-in degrades to a governed provider
    refusal rather than to silent fallback or unpriced execution. Exactly
    one candidate is declared, so no uncontrolled fallback can occur.
    """

    from dataclasses import replace as _replace

    from app.forge.adapters.openrouter import (
        build_openrouter_adapter,
        openrouter_config_from_environment,
    )

    config = openrouter_config_from_environment()
    if not config.model.strip():
        config = _replace(config, model=DEFAULT_OPENROUTER_MODEL)
    pricing = _openrouter_pricing_from_env(config)
    if pricing is not None:
        config = _replace(config, pricing=pricing)
    ledger = _openrouter_ledger_from_env()
    # transport=None is the real HTTPS client. It is only exercised when
    # every adapter gate passes; otherwise generate() refuses before any
    # outbound attempt.
    adapter = build_openrouter_adapter(config, ledger=ledger)
    policy = RoutingPolicy(
        routes=(
            ModelRoute(
                route_id="ask-cerebus-openrouter",
                tasks=frozenset(_all_route_tasks()),
                depths=frozenset(_all_depths()),
                candidates=(
                    ModelCandidate(
                        provider_name=adapter.provider_name,
                        model=config.model,
                        structured=True,
                        timeout_seconds=config.timeout_seconds,
                        max_attempts=1,
                        estimated_cost_usd=config.max_attempt_cost_usd or 0.0,
                        cost_authoritative=pricing is not None,
                    ),
                ),
                total_deadline_seconds=config.timeout_seconds,
                local_test_mode=True,
            ),
        )
    )
    return GatewayService(
        providers={adapter.provider_name: adapter},
        policy=policy,
        clock=SimulatedClock(),
    )


@dataclass
class AskBundle:
    """Everything the HTTP boundary needs, with no hidden module state."""

    application: AskCerebusApplication
    authentication: ForgeAuthenticationService
    readiness: Callable[[], dict[str, Any]]
    corpus_generation: int
    dev_token: str
    store: InMemoryPersistenceGateway
    corpus_mode: str = "SYNTHETIC_DEMO"
    corpus_status: str = "READY"
    corpus_is_synthetic: bool = True
    #: Resolved ask provider (``FORGE_ASK_PROVIDER``). ``offline`` keeps the
    #: deterministic provider; ``openrouter`` wires the Book IV transport
    #: through the governed gateway without activating live inference.
    ask_provider: str = ASK_PROVIDER_OFFLINE

    def authenticate(self, credential: str | None) -> ForgePrincipal:
        return self.authentication.authenticate_bearer(credential, allow_anonymous=False)

    def context_for(self, principal: ForgePrincipal) -> AuthorizationContext:
        return authorization_context_for(principal)

    def issue_role_token(self, role: IdentityRole) -> str:
        """Issue a local session for an account with exactly ``role``.

        Used by local development and tests to prove the capability boundary:
        a role that lacks the ask capability is refused with 403 even though it
        authenticates successfully.
        """

        user = ForgeUser.create(roles=frozenset({role}), display_label=f"local {role.value}")
        self.store.create_user(user)
        return self.authentication.open_session(user, ttl=timedelta(days=1)).bearer_token


def statistics_mapping_for(corpus: Any) -> dict[str, dict[str, Any]]:
    """The authorized-statistic detail for a composed corpus.

    Canonical mode maps source-backed statistics onto the existing authorized
    detail contract.  Synthetic mode supplies the demonstration fixtures.  The
    two sets are never merged: a canonical composition that has no statistics
    returns an empty mapping, not the synthetic table.
    """

    if getattr(corpus, "statistics", None) is None:
        return dict(getattr(corpus, "statistics_by_evidence", {}) or {})

    mapping: dict[str, dict[str, Any]] = {}
    for entry in corpus.statistics.entries():
        identity = entry.identity
        mapping[entry.evidence_id] = {
            "metric": identity.measure,
            "event_identity": identity.conditioning_event,
            "conditioning_population": identity.population,
            "sample_size": identity.sample_size,
            "research_period": "",  # not stated by the source card
            "oos_status": entry.oos_status,
        }
    return mapping


def build_bundle(
    *,
    corpus: Any,
    snapshot_provider: Any = None,
    provision_dev_operator: bool | None = None,
    store: Any = None,
    ask_provider: str | None = None,
    historical_state_provider: Callable[..., dict[str, Any]] | None = None,
) -> AskBundle:
    """Wire the connected path over one explicit corpus composition.

    BA-54: the corpus is a required argument, so the serving path can never
    pick one silently.  The returned ``dev_token`` is the bearer credential for
    the seeded local operator; it is issued only in a development environment and
    authentication still runs through the real service on every request.

    The corpus composition supplies its own persistence port, so the same store
    backs authentication, sessions and the retrieval generation.

    BA-55 §3/§4: ``store`` lets the application composition inject the durable
    persistence port.  Authentication, sessions and identity then live in the
    database, and a revocation survives restart.  When no store is injected the
    corpus store is used (the development composition).
    """

    index = corpus.index
    gateway = corpus.store if store is None else store
    authentication = ForgeAuthenticationService(gateway)

    if provision_dev_operator is None:
        provision_dev_operator = config.ENVIRONMENT == "dev"

    # BA-53 security reconciliation (B), kept: synthetic operator provisioning
    # and its credential are a development-only composition.  BA-55 §4: a
    # private profile passes ``False`` and provisions nothing.
    dev_token = ""
    if provision_dev_operator:
        user = ForgeUser.create(
            roles=frozenset({IdentityRole.RESEARCH_ADMIN}),
            display_label="Local development operator",
        )
        gateway.create_user(user)
        issued = authentication.open_session(user, ttl=timedelta(days=30))
        dev_token = issued.bearer_token

    # BA-54 §10: resolve the snapshot context from the ONE materialized store.
    # No snapshot ⇒ no context ⇒ the router's existing bounded refusal.
    # BA-55 §7: the plan is instrument-bearing (``market`` / instrument
    # entities), so the context is resolved for the instrument the question
    # names.  No fallback to the first materialized instrument.
    def _snapshot_context_factory(plan: Any) -> Any:
        if snapshot_provider is None:
            return None
        resolver = getattr(snapshot_provider, "context_for", None)
        if resolver is None:
            return None
        return resolver(plan=plan)

    # BA-58 §3: the provider injection seam. The default keeps the
    # deterministic offline provider byte-identical to previous builds.
    selected_provider = _ask_provider_selection(ask_provider)
    provider_status = describe_ask_provider(selected=selected_provider)
    if selected_provider == ASK_PROVIDER_OPENROUTER:
        if provider_status["missing_requirements"]:
            logger.warning(
                "openrouter provider selected but not fully configured; "
                "live requests will refuse: %s",
                ", ".join(provider_status["missing_requirements"]),
            )
        gateway_factory: Callable[[Any], Any] = _openrouter_gateway
        inference_mode = OPENROUTER_INFERENCE_MODE
    else:
        gateway_factory = _offline_gateway
        inference_mode = OFFLINE_INFERENCE_MODE

    dependencies = AskDependencies(
        retrieval=AskCerebusRetrievalService(
            index,
            semantic=getattr(corpus, "semantic", None),
            snapshot_provider=snapshot_provider,
        ),
        snapshot_context_factory=(
            _snapshot_context_factory if snapshot_provider is not None else None
        ),
        packager=DetailAwarePackager(
            ContextPackager(), statistics_mapping_for(corpus)
        ),
        gateway_factory=gateway_factory,
        presenter=PresentationAdapter(),
        interpreter=interpret,
        inference_mode=inference_mode,
        historical_state_provider=historical_state_provider,
    )
    application = AskCerebusApplication(dependencies)

    corpus_status = getattr(corpus, "status", "READY")
    return AskBundle(
        application=application,
        authentication=authentication,
        readiness=lambda: readiness_payload(
            dependencies=dependencies,
            corpus_generation=index.generation_number,
            authentication="ready" if dev_token else "ready",
            extra={
                "dev_credential": "FORGE_ASK_DEV_TOKEN",
                "corpus_mode": getattr(corpus, "mode").value
                if hasattr(getattr(corpus, "mode", None), "value")
                else str(getattr(corpus, "mode", "UNKNOWN")),
                "corpus_status": corpus_status,
                "corpus_is_synthetic": bool(
                    getattr(corpus, "is_synthetic", True)
                ),
                # BA-58 §3: provider selection and availability, values
                # only, never secrets. The gateway entry stays honest:
                # the mode reports the wired provider, not a language model.
                "provider": provider_status,
            }
            if config.ENVIRONMENT == "dev"
            else {
                "corpus_mode": getattr(corpus, "mode").value
                if hasattr(getattr(corpus, "mode", None), "value")
                else str(getattr(corpus, "mode", "UNKNOWN")),
                "corpus_status": corpus_status,
                "corpus_is_synthetic": bool(
                    getattr(corpus, "is_synthetic", True)
                ),
                "provider": provider_status,
            },
        ),
        corpus_generation=index.generation_number,
        # The issued token is the local development credential. It is never
        # returned in an HTTP response and never written to a receipt.
        dev_token=dev_token,
        store=gateway,
        corpus_mode=getattr(corpus, "mode").value
        if hasattr(getattr(corpus, "mode", None), "value")
        else str(getattr(corpus, "mode", "UNKNOWN")),
        corpus_status=corpus_status,
        corpus_is_synthetic=bool(getattr(corpus, "is_synthetic", True)),
        ask_provider=selected_provider,
    )


def build_offline_bundle() -> AskBundle:
    """The BA-51 demonstration bundle: synthetic corpus, offline provider.

    Kept as an explicit, named composition.  Product serving uses
    ``app.forge.service.app_composition.build_app_composition`` instead, which
    defaults to the canonical corpus.
    """

    from app.forge.ask_cerebus.corpus_composition import CorpusMode, build_corpus

    return build_bundle(corpus=build_corpus(CorpusMode.SYNTHETIC_DEMO))


__all__ = [
    "ASK_PROVIDERS",
    "ASK_PROVIDER_ENV_VAR",
    "ASK_PROVIDER_OFFLINE",
    "ASK_PROVIDER_OPENROUTER",
    "ASK_REQUIRED_CAPABILITY",
    "AskBundle",
    "DEFAULT_DEV_TOKEN",
    "DEFAULT_OPENROUTER_MODEL",
    "OFFLINE_INFERENCE_MODE",
    "OPENROUTER_INFERENCE_MODE",
    "AuthenticationFailure",
    "authorization_context_for",
    "build_bundle",
    "build_offline_bundle",
    "describe_ask_provider",
]
