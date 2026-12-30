"""Connected Ask CEREBUS application service (BA-51).

One authenticated question traverses the existing governed chain, in order:

    query
      -> Authentication                 (route boundary, before this service)
      -> AuthorizationContext           (route boundary, before this service)
      -> Interpretation                 interpreter.interpret
      -> Authorized retrieval           AskCerebusRetrievalService.retrieve
      -> Context assembly               ContextPackager.pack
      -> GatewayService                 GatewayService.generate
      -> IV.5 answer validation         answer.service.validate_answer
      -> Book V presentation            PresentationAdapter.present
      -> HTTP response                  ask_routes

Nothing is re-implemented here. This module owns only the sequencing, the
identity of each governed artifact and the mapping from a governed outcome to
an HTTP status. Inference is injected: the composition decides whether the
provider is the deterministic offline provider or a live provider.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from app.forge.ask_cerebus.answer.schema import ValidatedAnswer
from app.forge.ask_cerebus.answer.service import validate_answer
from app.forge.ask_cerebus.context.service import ContextPackager
from app.forge.ask_cerebus.historical_state import resolve_historical_state
from app.forge.ask_cerebus.interpreter.interpret import interpret
from app.forge.ask_cerebus.llm_gateway.draft import GatewayDraft, GatewayRefusal
from app.forge.ask_cerebus.retrieval.service import AskCerebusRetrievalService
from app.forge.book_v.presentation.adapter import PresentationAdapter

#: Governed outcome labels exposed to the caller.
OUTCOME_ANSWER = "ANSWER"
OUTCOME_REFUSAL = "REFUSAL"
OUTCOME_RETRIEVAL_REFUSAL = "RETRIEVAL_REFUSAL"
OUTCOME_PROVIDER_REFUSAL = "PROVIDER_REFUSAL"


@dataclass(frozen=True)
class AskOutcome:
    """One governed outcome plus the identities needed to audit it."""

    outcome: str
    http_status: int
    payload: dict[str, Any]
    plan_id: str = ""
    package_id: str = ""
    route_id: str = ""
    inference_mode: str = ""
    code: str | None = None
    stage: str = ""
    notes: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class AskDependencies:
    """Injected ports. Every one of them is an existing FORGE service."""

    retrieval: AskCerebusRetrievalService
    packager: ContextPackager
    gateway_factory: Callable[[Any], Any]
    presenter: PresentationAdapter
    interpreter: Callable[[str], Any] = interpret
    inference_mode: str = "deterministic-offline"
    #: BA-54 §10: optional resolver for the governed snapshot context.  It is a
    #: dependency, not a default: when it is absent (or returns ``None``) the
    #: intelligence router refuses with its existing bounded codes, so no
    #: current-market answer can be produced without a materialized snapshot.
    snapshot_context_factory: Callable[[Any], Any] | None = None
    #: BA-60: optional recorded-historical-state resolver used only for the
    #: six explicit historical-state Ask capabilities. BA-59 research
    #: questions continue through the unchanged governed corpus chain.
    historical_state_provider: Callable[..., dict[str, Any]] | None = None


def _plan_id(plan: Any) -> str:
    return str(getattr(plan, "plan_id", "") or "")


def _package_id(package: Any) -> str:
    return str(getattr(package, "package_id", "") or "")


def _gateway_code(outcome: Any) -> str:
    code = getattr(outcome, "code", None)
    return str(getattr(code, "value", code) or "")


def _context_refusal_code(refusal: Any) -> str:
    code = getattr(refusal, "code", None)
    return str(getattr(code, "value", code) or "")


class AskCerebusApplication:
    """Sequences the ratified chain for one authenticated question."""

    def __init__(self, dependencies: AskDependencies) -> None:
        self._deps = dependencies

    @property
    def inference_mode(self) -> str:
        return self._deps.inference_mode

    def answer(
        self,
        query: str,
        *,
        principal: Any,
        context: Any,
        correlation_id: str = "",
        historical_context: Any = None,
    ) -> AskOutcome:
        deps = self._deps
        historical = resolve_historical_state(
            query,
            historical_context,
            deps.historical_state_provider,
            inference_mode=deps.inference_mode,
        )
        if historical is not None:
            answered = historical.outcome == "ANSWER"
            return AskOutcome(
                outcome=OUTCOME_ANSWER if answered else OUTCOME_REFUSAL,
                http_status=historical.http_status,
                payload=historical.payload,
                route_id=str(historical.payload.get("route_id", "") or ""),
                inference_mode=deps.inference_mode,
                code=None if answered else historical.code,
                stage=historical.stage,
            )
        plan = deps.interpreter(query)
        plan_id = _plan_id(plan)

        snapshot_context = None
        if deps.snapshot_context_factory is not None:
            try:
                snapshot_context = deps.snapshot_context_factory(plan)
            except Exception:  # a resolver failure is a refusal, not a crash
                snapshot_context = None

        bundle = deps.retrieval.retrieve(
            plan,
            principal,
            context,
            snapshot_context=snapshot_context,
            correlation_id=correlation_id,
        )

        package = deps.packager.pack(plan, bundle)
        if not hasattr(package, "sections"):
            # Context assembly refused before any provider could be called.
            code = _context_refusal_code(package)
            return AskOutcome(
                outcome=OUTCOME_RETRIEVAL_REFUSAL,
                http_status=200,
                payload={
                    "outcome": "CONTEXT_REFUSAL",
                    "code": code,
                    "detail": str(getattr(package, "detail", "") or ""),
                    "plan_id": plan_id,
                },
                plan_id=plan_id,
                inference_mode=deps.inference_mode,
                code=code,
                stage="context",
            )

        package_id = _package_id(package)
        gateway = deps.gateway_factory(package)
        result = gateway.generate(package)

        if isinstance(result, GatewayRefusal):
            code = _gateway_code(result)
            return AskOutcome(
                outcome=OUTCOME_PROVIDER_REFUSAL,
                http_status=502,
                payload={
                    "outcome": "GATEWAY_REFUSAL",
                    "code": code,
                    "detail": str(getattr(result, "detail", "") or ""),
                    "plan_id": plan_id,
                    "package_id": package_id,
                    "route_id": str(getattr(result, "route_id", "") or ""),
                },
                plan_id=plan_id,
                package_id=package_id,
                route_id=str(getattr(result, "route_id", "") or ""),
                inference_mode=deps.inference_mode,
                code=code,
                stage="gateway",
            )

        assert isinstance(result, GatewayDraft)
        validation = validate_answer(result, package)
        presented = deps.presenter.present(validation)
        payload = presented.payload()

        is_answer = isinstance(validation, ValidatedAnswer)
        payload["outcome_service"] = OUTCOME_ANSWER if is_answer else OUTCOME_REFUSAL
        payload["plan_id"] = plan_id
        payload["package_id"] = package_id
        payload["route_id"] = str(getattr(result, "route_id", "") or "")
        payload["inference_mode"] = deps.inference_mode
        payload["question"] = query

        code = None if is_answer else str(getattr(validation, "code", "") or "")
        if not is_answer:
            raw = getattr(validation, "code", None)
            code = str(getattr(raw, "value", raw) or "")

        return AskOutcome(
            outcome=OUTCOME_ANSWER if is_answer else OUTCOME_REFUSAL,
            http_status=200,
            payload=payload,
            plan_id=plan_id,
            package_id=package_id,
            route_id=str(getattr(result, "route_id", "") or ""),
            inference_mode=deps.inference_mode,
            code=code,
            stage="presentation",
        )


def readiness_payload(
    *,
    dependencies: AskDependencies,
    corpus_generation: int | None,
    authentication: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dependency-readiness report for the connected endpoint.

    Absent measurements are reported as unavailable; an observed zero is
    reported as zero. Nothing is inferred.
    """

    generation = corpus_generation
    ready = generation is not None and generation > 0
    return {
        "status": "ready" if ready else "degraded",
        "inference_mode": dependencies.inference_mode,
        "dependencies": {
            "corpus_index": {
                "status": "ready" if ready else "unavailable",
                "generation": generation,
            },
            "retrieval": {
                "status": "ready",
                "service": type(dependencies.retrieval).__name__,
            },
            "context": {
                "status": "ready",
                "service": type(dependencies.packager).__name__,
            },
            "gateway": {
                "status": "ready",
                "provider_mode": dependencies.inference_mode,
            },
            "validator": {"status": "ready", "contract": "IV.5"},
            "presentation": {
                "status": "ready",
                "service": type(dependencies.presenter).__name__,
            },
            "authentication": {"status": authentication},
        },
        **(extra or {}),
    }


__all__ = [
    "AskCerebusApplication",
    "AskDependencies",
    "AskOutcome",
    "OUTCOME_ANSWER",
    "OUTCOME_PROVIDER_REFUSAL",
    "OUTCOME_REFUSAL",
    "OUTCOME_RETRIEVAL_REFUSAL",
    "readiness_payload",
]
