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

    dependencies = AskDependencies(
        retrieval=AskCerebusRetrievalService(
            index, snapshot_provider=snapshot_provider
        ),
        snapshot_context_factory=(
            _snapshot_context_factory if snapshot_provider is not None else None
        ),
        packager=DetailAwarePackager(
            ContextPackager(), statistics_mapping_for(corpus)
        ),
        gateway_factory=_offline_gateway,
        presenter=PresentationAdapter(),
        interpreter=interpret,
        inference_mode="deterministic-offline",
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
    "ASK_REQUIRED_CAPABILITY",
    "AskBundle",
    "DEFAULT_DEV_TOKEN",
    "AuthenticationFailure",
    "authorization_context_for",
    "build_offline_bundle",
]
