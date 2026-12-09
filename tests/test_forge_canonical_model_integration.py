"""BA-54 canonical model integration acceptance.

These tests exercise the **actually mounted** application (``app.main:app``), not
a separately constructed router, because the BA-53 defect was exactly that the
Ask session and the mounted market router were not demonstrably the same
authority.

Every assertion is about observed behavior: an HTTP status, a rendered value, a
materialized snapshot digest, or an honest refusal.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.forge.ask_cerebus.corpus_composition import CorpusMode, build_corpus
from app.forge.market_data.bars import Bar, Finality, ProvenanceKind
from app.forge.market_data.quality import QualityFlag
from app.forge.research.canonical_research import load_canonical_research
from app.forge.service.app_composition import build_app_composition
from app.forge.service.market_feed import (
    FeedMode,
    MarketDataFeed,
    build_market_feed,
    build_operator_live_feed,
)
from app.forge.service.model_materialization import (
    XAU_MODEL_ID,
    XAU_MODEL_VERSION,
    MaterializationUnavailable,
    XauGameMaterializer,
)

PROTECTED_PATHS = (
    "/forge/v1/ask/session/verify",
    "/forge/v1/markets",
    "/forge/v1/models",
    "/forge/v1/research",
)


@pytest.fixture(scope="module")
def mounted():
    app = main_module.app
    # BA-56 §2: the composition is built at FastAPI startup, not at
    # import, so the TestClient context must be entered to run startup
    # before forge_composition is available on app.state.
    with TestClient(app) as client:
        composition = app.state.forge_composition
        yield app, composition, client


@pytest.fixture(scope="module")
def auth_headers(mounted):
    _, composition, _ = mounted
    assert composition.dev_token, "the dev composition must issue a local session"
    return {"Authorization": f"Bearer {composition.dev_token}"}


# ---------------------------------------------------------------------------
# A. One shared authentication authority
# ---------------------------------------------------------------------------


def test_one_session_reaches_every_surface(mounted, auth_headers):
    _, _, client = mounted
    for path in PROTECTED_PATHS:
        response = client.get(path, headers=auth_headers)
        assert response.status_code == 200, f"{path} -> {response.status_code}"


def test_unauthenticated_requests_are_refused_everywhere(mounted):
    _, _, client = mounted
    for path in PROTECTED_PATHS:
        assert client.get(path).status_code == 401


def test_readiness_stays_anonymous(mounted):
    _, _, client = mounted
    assert client.get("/forge/v1/markets/readiness").status_code == 200
    assert client.get("/forge/v1/models/readiness").status_code == 200


def test_revocation_closes_every_surface(mounted):
    """One revocation closes Ask, Markets, Models and Research together."""

    _, composition, client = mounted
    from app.forge.identity import ForgeUser, IdentityRole

    user = ForgeUser.create(
        roles=frozenset({IdentityRole.RESEARCH_ADMIN}), display_label="revocation probe"
    )
    composition.store.create_user(user)
    token = composition.authentication.open_session(
        user, ttl=timedelta(days=1)
    ).bearer_token
    headers = {"Authorization": f"Bearer {token}"}

    for path in PROTECTED_PATHS:
        assert client.get(path, headers=headers).status_code == 200

    principal = composition.authentication.authenticate_bearer(
        headers["Authorization"], allow_anonymous=False
    )
    assert composition.authentication.revoke_all_sessions(principal) >= 1

    for path in PROTECTED_PATHS:
        assert client.get(path, headers=headers).status_code == 401
    # The separately issued module session is unaffected by another user's
    # revocation: revocation is scoped to the principal, not global.
    assert client.get("/forge/v1/markets", headers={
        "Authorization": f"Bearer {composition.dev_token}"
    }).status_code == 200


def test_capability_boundary_still_applies(mounted):
    _, composition, client = mounted
    from app.forge.identity import ForgeUser, IdentityRole

    user = ForgeUser.create(
        roles=frozenset({IdentityRole.USER}), display_label="no capability"
    )
    composition.store.create_user(user)
    token = composition.authentication.open_session(user, ttl=timedelta(hours=1)).bearer_token
    response = client.get("/forge/v1/models", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403
    assert response.json()["code"] == "CAPABILITY_REQUIRED"


# ---------------------------------------------------------------------------
# C. Canonical source inventory
# ---------------------------------------------------------------------------


def test_canonical_corpus_is_real_and_not_synthetic(mounted):
    _, composition, _ = mounted
    payload = composition.corpus.status_payload()
    assert payload["mode"] == CorpusMode.CANONICAL_LOCAL_RESEARCH.value
    assert payload["status"] == "READY"
    assert payload["is_synthetic"] is False
    assert payload["evidence_count"] == 10
    assert payload["model_count"] == 7
    assert payload["generation"] >= 1


def test_source_inventory_reports_nothing_missing_in_this_repository():
    bundle = load_canonical_research(".")
    assert bundle.missing_sources == ()
    assert len(bundle.evidence) == 10
    assert len(bundle.claims) == 10
    assert len(bundle.models) == 7
    for record in bundle.evidence:
        assert record.content_digest.startswith("sha256:")
        assert record.source_path.startswith("corpus/canonical/")


def test_incomplete_cards_report_missing_fields_instead_of_inventing_them():
    bundle = load_canonical_research(".")
    for record in bundle.evidence:
        if record.is_complete:
            continue
        assert record.unavailable_fields, "an incomplete card must name its gaps"
        for name in record.unavailable_fields:
            assert getattr(record, name) is None


def test_registered_models_resolve_against_the_frozen_registry():
    bundle = load_canonical_research(".")
    for model in bundle.models:
        assert model.registry_resolved is True
        assert model.model_version, "a resolved model carries its exact version"
        assert model.runtime_available is True


# ---------------------------------------------------------------------------
# D. Real research ingestion
# ---------------------------------------------------------------------------


def test_source_backed_statistics_keep_their_identity(mounted, auth_headers):
    _, _, client = mounted
    payload = client.get("/forge/v1/research/statistics", headers=auth_headers).json()
    assert payload["outcome"] == "OK"
    assert payload["gate"] == "EV-GATE-09"
    assert payload["status"] == "UNRATIFIED"
    assert payload["ratified"] == 0

    by_id = {item["evidence_id"]: item for item in payload["statistics"]}
    statistic = by_id["EV.XAU.PROMOTION.68_80.V1"]
    assert statistic["numerator"] == 42
    assert statistic["denominator"] == 48
    assert statistic["reported_value"] == "87.5%"
    identity = statistic["statistic"]
    assert identity["population"] == "XAUUSD"
    assert identity["sample_size"] == 48
    assert identity["measure"] == "CONDITIONAL_COMPLETION"
    assert identity["units"] == "RATIO"
    assert "68-state" in identity["conditioning_event"]
    assert "target_definition" in identity
    assert statistic["source_path"].startswith("corpus/canonical/")


def test_synthetic_statistics_cannot_masquerade_as_canonical(mounted, auth_headers):
    _, composition, client = mounted
    from app.forge.ask_cerebus.offline_corpus import EVIDENCE_STATISTICS

    payload = client.get("/forge/v1/research/statistics", headers=auth_headers).json()
    served = {item["evidence_id"] for item in payload["statistics"]}
    assert served.isdisjoint(set(EVIDENCE_STATISTICS))
    # The synthetic corpus' evidence id is not present in the canonical store.
    assert composition.corpus.evidence_for("EV.XAU.SUPPORTED.V1") is None


def test_research_inventory_is_exposure_gated(mounted):
    _, composition, client = mounted
    from app.forge.identity import ForgeUser, IdentityRole

    user = ForgeUser.create(roles=frozenset({IdentityRole.USER}), display_label="plain")
    composition.store.create_user(user)
    token = composition.authentication.open_session(user, ttl=timedelta(hours=1)).bearer_token
    response = client.get(
        "/forge/v1/research/EV.XAU.PROMOTION.68_80.V1",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403


def test_research_detail_hides_numbers_without_research_capability(mounted):
    _, composition, client = mounted
    from app.forge.identity import ForgeUser, IdentityRole

    # USER lacks both corpus.read.member and evidence.read.research, so the
    # detail route refuses entirely: no partial leak.
    user = ForgeUser.create(roles=frozenset({IdentityRole.USER}), display_label="plain2")
    composition.store.create_user(user)
    token = composition.authentication.open_session(user, ttl=timedelta(hours=1)).bearer_token
    body = client.get(
        "/forge/v1/research/EV.XAU.PROMOTION.68_80.V1",
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    assert "sample_size" not in body
    assert "reported_rate" not in body


def test_unknown_evidence_is_a_bounded_refusal(mounted, auth_headers):
    _, _, client = mounted
    response = client.get("/forge/v1/research/EV.DOES.NOT.EXIST.V1", headers=auth_headers)
    assert response.status_code == 404
    assert response.json()["code"] == "UNKNOWN_EVIDENCE"


# ---------------------------------------------------------------------------
# E/F. Executable model materialization and deterministic replay
# ---------------------------------------------------------------------------


def _closed_bars(start: datetime, count: int = 96) -> tuple[Bar, ...]:
    bars: list[Bar] = []
    price = Decimal("2650.00")
    for index in range(count):
        open_time = start + timedelta(minutes=5 * index)
        close_time = open_time + timedelta(minutes=5)
        drift = Decimal("0.10") if index % 3 else Decimal("-0.05")
        open_price = price
        close_price = price + drift
        bars.append(
            Bar(
                instrument_id="XAUUSD",
                timeframe="M5",
                open_time=open_time,
                close_time=close_time,
                open=open_price,
                high=max(open_price, close_price) + Decimal("0.12"),
                low=min(open_price, close_price) - Decimal("0.12"),
                close=close_price,
                volume=Decimal("100"),
                provider="replay-fixture",
                finality=Finality.FINAL,
                source_timestamp=close_time,
                quality_flags=frozenset({QualityFlag.COMPLETE}),
                provenance=ProvenanceKind.SOURCE_SLICE,
                source_ref="acceptance",
            )
        )
        price = close_price
    return tuple(bars)


def test_xau_model_materializes_through_the_runtime():
    materializer = XauGameMaterializer()
    as_of = datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)
    snapshot = materializer.materialize(
        instrument_id="XAUUSD",
        bars=_closed_bars(datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc)),
        as_of=as_of,
    )
    assert snapshot.model_id == XAU_MODEL_ID
    assert snapshot.model_version == XAU_MODEL_VERSION
    assert snapshot.layer == "CROSS_LAYER"
    assert len(snapshot.output_hash) == 64
    assert snapshot.snapshot_digest.startswith("sha256:")
    labels = {item["label"] for item in snapshot.sub_states}
    assert labels == {"L3", "L2", "L1", "CONFIRMATION"}
    # The model declares no direction; the measurement is reported as measured.
    assert snapshot.directional_state["model_declares_direction"] is False
    assert snapshot.directional_state["measured_range_direction"] in {"UP", "DOWN", "FLAT"}
    assert snapshot.setup_eligibility["eligible"] is None
    assert snapshot.structural_levels == ()


def test_materialization_is_reproducible():
    materializer = XauGameMaterializer()
    as_of = datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)
    bars = _closed_bars(datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc))
    first = materializer.materialize(instrument_id="XAUUSD", bars=bars, as_of=as_of)
    second = materializer.materialize(instrument_id="XAUUSD", bars=bars, as_of=as_of)
    assert first.output_hash == second.output_hash
    assert first.snapshot_digest == second.snapshot_digest


def test_no_future_data_enters_an_earlier_checkpoint():
    materializer = XauGameMaterializer()
    bars = _closed_bars(datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc))
    early = materializer.materialize(
        instrument_id="XAUUSD",
        bars=bars,
        as_of=datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc),
    )
    late = materializer.materialize(
        instrument_id="XAUUSD",
        bars=bars,
        as_of=datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc),
    )
    assert early.input_bar_count < late.input_bar_count
    assert early.output_hash != late.output_hash


def test_a_forming_bar_cannot_become_a_final_structural_fact():
    """A non-final bar with absurd values must not move any structural fact."""

    materializer = XauGameMaterializer()
    as_of = datetime(2026, 12, 7, 13, 6, tzinfo=timezone.utc)
    final_bars = _closed_bars(datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc))
    reference = materializer.materialize(
        instrument_id="XAUUSD", bars=final_bars, as_of=as_of
    )

    poisoned = Bar(
        instrument_id="XAUUSD",
        timeframe="M5",
        open_time=datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc),
        close_time=datetime(2026, 12, 7, 13, 5, tzinfo=timezone.utc),
        open=Decimal("2650.00"),
        high=Decimal("9999.99"),
        low=Decimal("1.00"),
        close=Decimal("9999.99"),
        volume=Decimal("1"),
        provider="replay-fixture",
        finality=Finality.NONFINAL,
        source_timestamp=datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc),
        quality_flags=frozenset({QualityFlag.NONFINAL}),
        provenance=ProvenanceKind.SOURCE_SLICE,
        source_ref="forming",
    )
    with_forming = materializer.materialize(
        instrument_id="XAUUSD",
        bars=tuple(final_bars) + (poisoned,),
        as_of=as_of,
    )
    # The forming bar is excluded entirely, so every structural fact is equal.
    assert with_forming.snapshot_digest == reference.snapshot_digest
    assert with_forming.seed == reference.seed
    assert with_forming.input_bar_count == reference.input_bar_count


def test_missing_seed_window_produces_a_bounded_refusal():
    materializer = XauGameMaterializer()
    with pytest.raises(MaterializationUnavailable) as excinfo:
        materializer.materialize(
            instrument_id="XAUUSD",
            bars=_closed_bars(
                datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc), count=6
            ),
            as_of=datetime(2026, 12, 7, 19, 0, tzinfo=timezone.utc),
        )
    assert excinfo.value.limitation.value == "SEED_MEASUREMENT_UNAVAILABLE"


def test_non_materializable_instrument_refuses():
    materializer = XauGameMaterializer()
    with pytest.raises(MaterializationUnavailable) as excinfo:
        materializer.materialize(
            instrument_id="SPX", bars=(), as_of=datetime(2026, 12, 7, tzinfo=timezone.utc)
        )
    assert excinfo.value.limitation.value == "INSTRUMENT_NOT_MATERIALIZABLE"


# ---------------------------------------------------------------------------
# B/D. Feed composition and qualification
# ---------------------------------------------------------------------------


def test_offline_replay_feed_opens_no_provider_and_never_qualifies():
    feed = build_market_feed()
    assert feed.mode is FeedMode.OFFLINE_REPLAY
    assert feed.configured_instruments() == ("XAUUSD",)
    now = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
    feed._clock = lambda: now
    feed.ingest_window(
        instrument_id="XAUUSD",
        timeframe="M5",
        start=now - timedelta(hours=20),
        end=now,
        limit=300,
    )
    state = feed.instrument_state("XAUUSD")
    assert state["state"] == "CONFIGURED_NOT_QUALIFIED"
    assert state["reason"] == "synthetic_fixture_observations_cannot_qualify"

    view = feed.market_view("XAUUSD")
    assert view.qualification["provider_configured"] is True
    assert view.qualification["provider_qualified"] is False
    assert view.qualification["live_observation_verified"] is False
    assert view.qualification["qualified_for_current_intelligence"] is False
    assert view.data_is_synthetic is True
    assert view.active_model == f"{XAU_MODEL_ID}@{XAU_MODEL_VERSION}"
    assert view.model_snapshot is not None


def test_stale_and_future_observations_cannot_qualify():
    feed = MarketDataFeed(
        build_market_feed()._registry, mode=FeedMode.OFFLINE_REPLAY
    )
    now = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
    feed._clock = lambda: now
    future = now + timedelta(hours=6)
    bars = _closed_bars(future - timedelta(hours=8), count=96)
    # A future-dated observation cannot pass the cutoff filter.
    assert feed._qualify(bars, feed._sources.get(("XAUUSD", "M5")), "OK")[0] is False
    from app.forge.service.market_feed import ObservationSource

    qualified, reason = feed._qualify(
        bars, ObservationSource.SYNTHETIC_FIXTURE, "OK"
    )
    assert qualified is False
    assert "cannot_qualify" in reason


def test_operator_live_mode_requires_a_present_credential():
    from app.forge.market_data.errors import ConventionViolationError

    with pytest.raises(ConventionViolationError):
        build_operator_live_feed(
            provider=object(),
            credentials_present=False,
            instruments=("XAUUSD",),
        )
    with pytest.raises(ConventionViolationError):
        build_market_feed(mode=FeedMode.OPERATOR_LIVE)


def test_monthly_structure_reads_the_monthly_timeframe():
    feed = build_market_feed()
    now = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
    feed._clock = lambda: now
    view = feed.market_view("XAUUSD")
    # No M1 series was ingested, so the monthly structure reports NO_DATA and
    # is not silently answered by the weekly series.
    assert view.monthly_structure == {"bars": 0, "span": "NO_DATA"}
    assert view.weekly_structure == {"bars": 0, "span": "NO_DATA"}


def test_session_state_is_not_derived_from_a_rolling_hour():
    feed = build_market_feed()
    view = feed.market_view("XAUUSD")
    assert view.session_state is None
    assert view.session_basis.startswith("NO_CANONICAL_SESSION_DEFINITION")


# ---------------------------------------------------------------------------
# G. Models surface
# ---------------------------------------------------------------------------


def test_models_surface_lists_the_registered_inventory(mounted, auth_headers):
    _, _, client = mounted
    payload = client.get("/forge/v1/models", headers=auth_headers).json()
    assert payload["outcome"] == "OK"
    assert payload["count"] == 8
    by_id = {item["model_id"]: item for item in payload["models"]}
    xau = by_id[XAU_MODEL_ID]
    assert xau["model_version"] == XAU_MODEL_VERSION
    assert xau["registry_resolved"] is True
    assert xau["runtime_available"] is True
    assert xau["materializable"] is True
    assert xau["market_scope"] == ["XAUUSD"]
    # Only the materialized family claims materializability.
    materializable = [item for item in payload["models"] if item["materializable"]]
    assert [item["model_id"] for item in materializable] == [XAU_MODEL_ID]


def test_models_readiness_reports_the_corpus(mounted):
    _, _, client = mounted
    payload = client.get("/forge/v1/models/readiness").json()
    assert payload["service"] == "models"
    assert payload["registered"] == 8
    assert payload["corpus"]["mode"] == CorpusMode.CANONICAL_LOCAL_RESEARCH.value


def test_model_detail_returns_source_backed_claims(mounted, auth_headers):
    _, _, client = mounted
    payload = client.get(f"/forge/v1/models/{XAU_MODEL_ID}", headers=auth_headers).json()
    assert payload["outcome"] == "OK"
    claim_ids = {claim["claim_id"] for claim in payload["claims"]}
    assert "CL.XAU.PROMOTION.68_80" in claim_ids
    evidence_ids = {item["evidence_id"] for item in payload["evidence"]}
    assert "EV.XAU.PROMOTION.68_80.V1" in evidence_ids


def test_unknown_model_is_a_bounded_refusal(mounted, auth_headers):
    _, _, client = mounted
    response = client.get("/forge/v1/models/NOT.A.MODEL.V1", headers=auth_headers)
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# H. Ask consumes the same snapshot identity
# ---------------------------------------------------------------------------


def test_ask_snapshot_provider_shares_the_market_snapshot(mounted):
    app, composition, client = mounted
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
    composition.feed._clock = lambda: now
    composition.feed.ingest_window(
        instrument_id="XAUUSD",
        timeframe="M5",
        start=now - timedelta(hours=20),
        end=now,
        limit=300,
    )
    snapshot = composition.snapshots.latest("XAUUSD")
    assert snapshot is not None

    context = composition.snapshot_provider.context_for("XAUUSD")
    assert context is not None
    assert context.instrument_id == snapshot.instrument_id
    assert context.model_id == snapshot.model_id
    assert context.model_version == snapshot.model_version
    assert context.as_of == snapshot.as_of

    # The HTTP market view exposes the same snapshot identity.
    headers = {"Authorization": f"Bearer {composition.dev_token}"}
    view = client.get("/forge/v1/markets/XAUUSD", headers=headers).json()["market"]
    assert view["model_snapshot"]["snapshot_id"] == snapshot.snapshot_id
    assert view["model_snapshot"]["snapshot_digest"] == snapshot.snapshot_digest


# ---------------------------------------------------------------------------
# §5. Corpus composition modes never fall back
# ---------------------------------------------------------------------------


def test_canonical_mode_with_no_sources_is_unavailable_not_synthetic(tmp_path):
    corpus = build_corpus(CorpusMode.CANONICAL_LOCAL_RESEARCH, repo_root=tmp_path)
    assert corpus.status == "UNAVAILABLE"
    assert corpus.is_synthetic is False
    assert corpus.generation == 0
    assert corpus.unavailable_reason
    assert corpus.statistics is None


def test_authorized_modes_refuse_without_an_authorized_source():
    for mode in (
        CorpusMode.AUTHORIZED_HISTORICAL_REPLAY,
        CorpusMode.AUTHORIZED_LIVE,
    ):
        corpus = build_corpus(mode)
        assert corpus.status == "UNAVAILABLE"
        assert "operator-authorized" in (corpus.unavailable_reason or "")


def test_ask_intelligence_route_resolves_the_shared_snapshot(mounted):
    """The Ask intelligence router serves the same snapshot identity."""

    _, composition, _ = mounted
    from datetime import datetime, timedelta, timezone

    from app.forge.ask_cerebus.interpreter.interpret import interpret
    from app.forge.ask_cerebus.retrieval.intelligence import route_intelligence

    now = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
    composition.feed._clock = lambda: now
    composition.feed.ingest_window(
        instrument_id="XAUUSD",
        timeframe="M5",
        start=now - timedelta(hours=20),
        end=now,
        limit=300,
    )
    snapshot = composition.snapshots.latest("XAUUSD")
    assert snapshot is not None

    plan = interpret(
        "What structural levels are defined by the gold game model on XAUUSD?"
    )
    # BA-55 §7: the instrument is named explicitly.  There is deliberately no
    # fallback to the first materialized instrument.
    context = composition.snapshot_provider.context_for("XAUUSD")
    assert context is not None
    route = route_intelligence(plan, context, composition.snapshot_provider)
    assert route.refs, "the router must return a ref, not silence"
    assert route.refs[0].snapshot_id == snapshot.snapshot_id
    assert route.refs[0].snapshot_hash == snapshot.snapshot_digest
    assert route.refs[0].model_id == snapshot.model_id


def test_ask_intelligence_route_refuses_without_a_snapshot():
    """No materialized snapshot means a governed refusal, never an answer."""

    from app.forge.ask_cerebus.interpreter.interpret import interpret
    from app.forge.ask_cerebus.retrieval.intelligence import route_intelligence
    from app.forge.service.snapshot_store import GovernedSnapshotStore

    provider = MaterializedSnapshotProviderForTest()
    plan = interpret(
        "What structural levels are defined by the gold game model on XAUUSD?"
    )
    assert provider.context_for(None) is None
    route = route_intelligence(plan, None, provider)
    assert route.refs == () or route.refs[0].view == "UNAVAILABLE"
    assert route.refusals, "a missing snapshot must produce a refusal"


def MaterializedSnapshotProviderForTest():
    from app.forge.ask_cerebus.retrieval.market_snapshot import (
        MaterializedSnapshotProvider,
    )
    from app.forge.service.snapshot_store import GovernedSnapshotStore

    return MaterializedSnapshotProvider(store=GovernedSnapshotStore())


def test_application_composition_uses_one_authority():
    composition = build_app_composition()
    assert composition.authentication is composition.ask.authentication
    assert composition.store is composition.ask.store
    status = composition.status()
    assert status["authority"]["surfaces"] == ["ask", "markets", "models", "research"]
    assert status["corpus"]["is_synthetic"] is False
