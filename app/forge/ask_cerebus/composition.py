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


def authorization_context_for(principal: ForgePrincipal) -> AuthorizationContext:
    """Resolve identity roles into capability atoms. Anonymous has none."""

    if not getattr(principal, "authenticated", False):
        return AuthorizationContext.empty()
    capabilities: set[str] = set()
    for role in getattr(principal, "roles", frozenset()):
        capabilities.update(_ROLE_CAPABILITIES.get(role, frozenset()))
    return AuthorizationContext(capabilities=frozenset(capabilities))


class DetailAwarePackager:
    """Context packaging that supplies the synthetic evidence statistics.

    The statistics are authorized detail for evidence the retrieval bundle
    already returned; the real ContextPackager still performs every contract,
    exposure and minimization check.
    """

    def __init__(self, inner: ContextPackager) -> None:
        self._inner = inner

    def pack(self, plan: Any, bundle: Any, *, detail: Any = None, budget: Any = None):
        if detail is None:
            statistics = []
            for ref in getattr(bundle, "evidence_refs", ()):
                evidence_id = getattr(ref, "evidence_id", "")
                meta = EVIDENCE_STATISTICS.get(evidence_id)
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


@dataclass
class AskBundle:
    """Everything the HTTP boundary needs, with no hidden module state."""

    application: AskCerebusApplication
    authentication: ForgeAuthenticationService
    readiness: Callable[[], dict[str, Any]]
    corpus_generation: int
    dev_token: str
    store: InMemoryPersistenceGateway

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


def build_offline_bundle() -> AskBundle:
    """Wire the connected path over the synthetic corpus and offline provider.

    The returned ``dev_token`` is the bearer credential for the seeded local
    operator. Authentication still runs through the real service: the token is
    hashed, looked up as a session, and validated for revocation, expiry and
    user state on every request.
    """

    index, gateway = build_demo_index()
    authentication = ForgeAuthenticationService(gateway)

    # BA-53 security reconciliation (B): synthetic operator provisioning and
    # its credential are a development-only composition. In any non-development
    # environment no operator is provisioned, no bearer token is issued and
    # nothing is logged, so an arbitrary nonempty token cannot unlock the app.
    dev_token = ""
    if config.ENVIRONMENT == "dev":
        user = ForgeUser.create(
            roles=frozenset({IdentityRole.RESEARCH_ADMIN}),
            display_label="Local development operator",
        )
        gateway.create_user(user)
        issued = authentication.open_session(user, ttl=timedelta(days=30))
        dev_token = issued.bearer_token

    dependencies = AskDependencies(
        retrieval=AskCerebusRetrievalService(index),
        packager=DetailAwarePackager(ContextPackager()),
        gateway_factory=_offline_gateway,
        presenter=PresentationAdapter(),
        interpreter=interpret,
        inference_mode="deterministic-offline",
    )
    application = AskCerebusApplication(dependencies)

    return AskBundle(
        application=application,
        authentication=authentication,
        readiness=lambda: readiness_payload(
            dependencies=dependencies,
            corpus_generation=index.generation_number,
            authentication="ready" if config.ENVIRONMENT == "dev" else "not_configured",
            extra={"dev_credential": "FORGE_ASK_DEV_TOKEN"}
            if config.ENVIRONMENT == "dev"
            else None,
        ),
        corpus_generation=index.generation_number,
        # The issued token is the local development credential. It is never
        # returned in an HTTP response and never written to a receipt.
        dev_token=dev_token,
        store=gateway,
    )


__all__ = [
    "ASK_REQUIRED_CAPABILITY",
    "AskBundle",
    "DEFAULT_DEV_TOKEN",
    "AuthenticationFailure",
    "authorization_context_for",
    "build_offline_bundle",
]
