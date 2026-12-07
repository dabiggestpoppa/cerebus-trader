"""BA-51 connected Ask CEREBUS endpoint — HTTP acceptance.

Every test drives the mounted endpoint through FastAPI's TestClient and the
exported composition, so the asserted behavior is the application's, not a
component's:

    authentication -> AuthorizationContext -> interpretation -> authorized
    retrieval -> context assembly -> GatewayService -> IV.5 -> Book V -> HTTP

Inference is the deterministic offline provider; no network, no credential and
no live provider is used.
"""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.forge.ask_cerebus.application import AskDependencies
from app.forge.ask_cerebus.composition import build_offline_bundle
from app.forge.ask_cerebus.llm_gateway.fake import FakeScript, GatewayFakeLLM
from app.forge.ask_cerebus.llm_gateway.policy import (
    ModelCandidate,
    ModelRoute,
    RoutingPolicy,
)
from app.forge.ask_cerebus.llm_gateway.service import GatewayService
from app.forge.ask_cerebus.offline_inference import build_offline_draft
from app.forge.ask_cerebus.interpreter.enums import Depth
from app.forge.ask_cerebus.llm_gateway.enums import RouteTask
from app.forge.identity import IdentityRole
from app.forge.providers.fakes import SimulatedClock
from app.forge.service.ask_routes import ASK_CONTRACT, create_ask_router

CANONICAL = "What is the gold game setup on XAUUSD?"
INSUFFICIENT = "Show me the BTC Tracker state."
CURRENT = "What state is Gold in right now?"


@pytest.fixture(scope="module")
def bundle():
    return build_offline_bundle()


@pytest.fixture(scope="module")
def client(bundle):
    app = FastAPI()
    app.include_router(create_ask_router(bundle=bundle))
    return TestClient(app)


@pytest.fixture(scope="module")
def auth(bundle):
    return {"Authorization": f"Bearer {bundle.dev_token}"}


def _ask(client, query, headers):
    return client.post("/forge/v1/ask", json={"query": query}, headers=headers)


# ---------------------------------------------------------------------------
# Boundary: authentication, capability, malformed input
# ---------------------------------------------------------------------------


def test_authentication_is_mandatory(client):
    response = _ask(client, CANONICAL, {})
    assert response.status_code == 401
    body = response.json()
    assert body["outcome"] == "AUTHENTICATION_REQUIRED"
    # Uniform failure: no reason, no principal, no echo of the credential.
    assert "detail" not in body


def test_invalid_credential_is_indistinguishable_from_absent(client):
    response = _ask(
        client, CANONICAL, {"Authorization": "Bearer not-a-real-session"}
    )
    assert response.status_code == 401
    assert response.json()["outcome"] == "AUTHENTICATION_REQUIRED"


def test_malformed_credential_scheme_is_refused(client):
    response = _ask(client, CANONICAL, {"Authorization": "Basic abc"})
    assert response.status_code == 401


def test_authenticated_role_without_capability_is_forbidden(client, bundle):
    token = bundle.issue_role_token(IdentityRole.USER)
    response = _ask(client, CANONICAL, {"Authorization": f"Bearer {token}"})
    assert response.status_code == 403
    body = response.json()
    assert body["outcome"] == "CAPABILITY_REQUIRED"
    assert body["required_capability"] == "corpus.read.member"


def test_blank_query_is_refused_at_the_boundary(client, auth):
    response = client.post("/forge/v1/ask", json={"query": "   "}, headers=auth)
    assert response.status_code == 422
    assert response.json()["outcome"] == "MALFORMED_REQUEST"


def test_missing_query_field_is_refused(client, auth):
    assert client.post("/forge/v1/ask", json={}, headers=auth).status_code == 422


# ---------------------------------------------------------------------------
# Supported answers
# ---------------------------------------------------------------------------


def test_supported_canonical_question_returns_a_validated_answer(client, auth):
    response = _ask(client, CANONICAL, auth)
    assert response.status_code == 200
    body = response.json()
    assert body["contract"] == ASK_CONTRACT
    assert body["outcome"] == "ANSWER"
    assert body["stage"] == "presentation"
    assert body["inference_mode"] == "deterministic-offline"

    data = body["data"]
    assert data["outcome"] == "VALIDATED_ANSWER"
    assert data["depth"] == "OPERATOR"
    assert data["sections"], "a validated answer must present sections"
    assert data["claims"], "a validated answer must present claims"
    citation_refs = {citation["source_ref_id"] for citation in data["citations"]}
    assert citation_refs, "a validated answer must carry citations"
    # The authorized surface is the projected citations plus the evidence each
    # citation carries; every claim reference resolves inside it.
    authorized_surface = set(citation_refs)
    for citation in data["citations"]:
        authorized_surface.update(citation["evidence_refs"])
    for claim in data["claims"]:
        assert set(claim["source_refs"]) <= authorized_surface
    # Identity is auditable end to end.
    assert data["plan_id"].startswith("PLAN.")
    assert data["package_id"]
    assert data["route_id"] == "ask-cerebus-offline"


def test_supported_numerical_question_presents_an_authorized_number(client, auth):
    response = _ask(client, CANONICAL, auth)
    assert response.status_code == 200
    data = response.json()["data"]
    numbers = data["numbers"]
    assert numbers, "the supported numerical question must present a number"
    authorized_surface = {citation["source_ref_id"] for citation in data["citations"]}
    for citation in data["citations"]:
        authorized_surface.update(citation["evidence_refs"])
    for number in numbers:
        assert number["value_text"]
        # The number is linked to an item inside the authorized surface.
        assert number["source_ref_id"] in authorized_surface


def test_answer_is_deterministic_across_repeated_requests(client, auth):
    first = _ask(client, CANONICAL, auth).json()["data"]
    second = _ask(client, CANONICAL, auth).json()["data"]
    assert first["answer_id"] == second["answer_id"]
    assert first["sections"] == second["sections"]
    assert first["claims"] == second["claims"]
    assert first["citations"] == second["citations"]
    assert first["numbers"] == second["numbers"]


# ---------------------------------------------------------------------------
# Governed refusals
# ---------------------------------------------------------------------------


def test_insufficient_evidence_is_a_governed_refusal_not_an_answer(client, auth):
    response = _ask(client, INSUFFICIENT, auth)
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "REFUSAL"
    data = body["data"]
    assert data["outcome"] == "GOVERNED_REFUSAL"
    assert data["code"] == "INSUFFICIENT_EVIDENCE"
    assert data["sections"] == []
    assert data["findings"], "a governed refusal must name its findings"
    assert body["stage"] == "presentation"


def test_current_market_question_with_unavailable_market_data_is_governed(
    client, auth
):
    """No live market provider is configured; nothing may be invented."""

    response = _ask(client, CURRENT, auth)
    body = response.json()
    assert response.status_code == 502
    assert body["outcome"] == "PROVIDER_REFUSAL"
    assert body["code"]
    assert body["stage"] == "gateway"
    # No answer content is present on a gateway refusal.
    assert "sections" not in body["data"]
    assert "claims" not in body["data"]


def test_provider_failure_is_handled_without_leaking_internals(bundle):
    """A provider failure maps to a governed 502 with a safe payload."""

    def failing_gateway(package):
        provider = GatewayFakeLLM(
            provider_name="failing",
            model="failing-model",
            scripts=(FakeScript(failure_class="timeout"),),
        )
        policy = RoutingPolicy(
            routes=(
                ModelRoute(
                    route_id="failing-route",
                    tasks=frozenset(RouteTask),
                    depths=frozenset(Depth),
                    candidates=(
                        ModelCandidate(
                            provider_name="failing",
                            model="failing-model",
                            timeout_seconds=5.0,
                        ),
                    ),
                    total_deadline_seconds=5.0,
                    local_test_mode=True,
                ),
            )
        )
        return GatewayService(
            providers={"failing": provider}, policy=policy, clock=SimulatedClock()
        )

    failing_deps = AskDependencies(
        retrieval=bundle.application._deps.retrieval,
        packager=bundle.application._deps.packager,
        gateway_factory=failing_gateway,
        presenter=bundle.application._deps.presenter,
        inference_mode="deterministic-offline",
    )
    from app.forge.ask_cerebus.application import AskCerebusApplication
    from app.forge.ask_cerebus.composition import AskBundle

    failing_bundle = AskBundle(
        application=AskCerebusApplication(failing_deps),
        authentication=bundle.authentication,
        readiness=bundle.readiness,
        corpus_generation=bundle.corpus_generation,
        dev_token=bundle.dev_token,
        store=bundle.store,
    )
    app = FastAPI()
    app.include_router(create_ask_router(bundle=failing_bundle))
    client = TestClient(app)

    response = _ask(client, CANONICAL, {"Authorization": f"Bearer {bundle.dev_token}"})
    assert response.status_code == 502
    body = response.json()
    assert body["outcome"] == "PROVIDER_REFUSAL"
    assert body["stage"] == "gateway"
    serialized = json.dumps(body).lower()
    for leaked in ("traceback", "sk-", str(bundle.dev_token).lower(), "prompt"):
        assert leaked not in serialized


# ---------------------------------------------------------------------------
# Presentation depth
# ---------------------------------------------------------------------------


def test_presentation_depth_follows_the_audience(client, auth):
    beginner = _ask(
        client, "Explain like a beginner: what is the gold game setup on XAUUSD?", auth
    ).json()["data"]
    operator = _ask(
        client, "Give the operator view of the gold game setup on XAUUSD", auth
    ).json()["data"]
    researcher = _ask(
        client, "For a researcher: what is the gold game setup on XAUUSD?", auth
    ).json()["data"]

    assert beginner["depth"] == "BEGINNER"
    assert operator["depth"] == "OPERATOR"
    assert researcher["depth"] == "RESEARCHER"
    # Depth changes presentation volume, never the underlying evidence.
    assert len(beginner["sections"]) < len(operator["sections"])


# ---------------------------------------------------------------------------
# Readiness and hygiene
# ---------------------------------------------------------------------------


def test_readiness_reports_actual_dependency_status(client):
    response = client.get("/forge/v1/ask/readiness")
    assert response.status_code == 200
    body = response.json()
    assert body["contract"] == ASK_CONTRACT
    assert body["status"] == "ready"
    dependencies = body["dependencies"]
    assert dependencies["corpus_index"]["status"] == "ready"
    assert dependencies["corpus_index"]["generation"] >= 1
    assert dependencies["gateway"]["provider_mode"] == "deterministic-offline"
    assert dependencies["authentication"]["status"] == "ready"


def test_responses_are_not_cacheable(client, auth):
    response = _ask(client, CANONICAL, auth)
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-request-id"]


def test_request_id_is_honoured_when_well_formed(client, auth):
    response = client.post(
        "/forge/v1/ask",
        json={"query": CANONICAL},
        headers={**auth, "X-Request-Id": "fg-ba51-test-0001"},
    )
    assert response.json()["request_id"] == "fg-ba51-test-0001"


def test_no_credential_or_prompt_material_is_echoed(client, auth, bundle):
    body = json.dumps(_ask(client, CANONICAL, auth).json())
    assert bundle.dev_token not in body
    assert "Authorization" not in body
    assert "Bearer" not in body


def test_offline_draft_is_derived_from_the_package_only():
    """The deterministic draft never invents content outside the package."""

    bundle = build_offline_bundle()
    principal = bundle.authenticate(f"Bearer {bundle.dev_token}")
    context = bundle.context_for(principal)
    deps = bundle.application._deps
    plan = deps.interpreter(CANONICAL)
    package = deps.packager.pack(plan, deps.retrieval.retrieve(plan, principal, context))
    draft = build_offline_draft(package)

    authorized_refs = {
        item.source_ref_id
        for section in package.sections
        for item in section.items
        if item.source_ref_id
    }
    for claim in draft["claims"]:
        assert set(claim["source_refs"]) <= authorized_refs
    for number in draft["numbers"]:
        assert number["source_ref_id"] in authorized_refs
    assert set(draft["citations"]) <= authorized_refs
