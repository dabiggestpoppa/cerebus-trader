"""BA-55 private-staging durability acceptance.

Every test here is about an observed behaviour: a persisted row read back after a
new connection, a durable session that still works after a restart, a historical
question answered with the requested checkpoint, a governed refusal, an HTTP
status.  Nothing asserts that a container looked present.

Portable SQL (SQLite) is used for the schema/identity truth the migrations
declare as portable; the PostgreSQL rehearsal is executed separately by
``scripts/ba55_rehearsal.py`` against a disposable database.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.forge.ask_cerebus.interpreter.interpret import interpret
from app.forge.ask_cerebus.retrieval.intelligence import SnapshotContext, route_intelligence
from app.forge.ask_cerebus.retrieval.market_snapshot import (
    MaterializedSnapshotProvider,
    instrument_from_plan,
)
from app.forge.identity import ForgeUser, IdentityRole, token_digest
from app.forge.persistence.memory import InMemoryPersistenceGateway
from app.forge.persistence.port import (
    PersistenceUnavailable,
    SessionNotFound,
)
from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway
from app.forge.persistence.sql.migrations import discover_migrations
from app.forge.persistence.unavailable import UnavailablePersistenceGateway
from app.forge.research.corpus_generation import (
    GENERATION_IDEMPOTENT,
    GENERATION_NEW,
    CorpusSource,
    InMemoryCorpusGenerationStore,
    SqlCorpusGenerationStore,
    build_generation,
    manifest_digest,
    publish_generation,
)
from app.forge.service.app_composition import build_app_composition
from app.forge.service.application_routes import create_application_router
from app.forge.service.ask_routes import create_ask_router
from app.forge.service.authentication import AuthenticationFailure, ForgeAuthenticationService
from app.forge.service.database import DatabaseRuntime
from app.forge.service.inference_boundary import (
    InferenceConfigurationError,
    InferenceMode,
    resolve_inference_boundary,
)
from app.forge.service.market_routes import create_market_router
from app.forge.service.model_materialization import (
    PROVENANCE_FIXTURE_REPLAY,
    PROVENANCE_QUALIFIED_LIVE,
    XAU_MODEL_ID,
    ModelSnapshot,
)
from app.forge.service.models_routes import create_models_router
from app.forge.service.observation_store import (
    ObservationRejected,
    SqlObservationStore,
    record_from_bar,
)
from app.forge.service.operating_profile import (
    OperatingProfile,
    ProfileConfigurationError,
    UnknownOperatingProfile,
    profile_from_environment,
    rules_for,
)
from app.forge.service.operator import (
    OperatorProvisionError,
    provision_operator,
    revoke_session_by_token,
)
from app.forge.service.security import SecuritySettings, install_error_envelopes, install_security
from app.forge.service.snapshot_persistence import SqlGovernedSnapshotStore
from app.forge.service.snapshot_store import (
    RESOLUTION_FUTURE_SNAPSHOT,
    RESOLUTION_HISTORICAL_UNAVAILABLE,
    RESOLUTION_INSTRUMENT_MISMATCH,
    RESOLUTION_MODEL_VERSION_MISMATCH,
    RESOLUTION_NO_SNAPSHOT_FOR_INSTRUMENT,
    RESOLUTION_UNKNOWN_SNAPSHOT_ID,
    GovernedSnapshotStore,
    SnapshotIdentityConflict,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _snapshot(
    *,
    instrument_id: str = "XAUUSD",
    model_id: str = XAU_MODEL_ID,
    model_version: str = "V1",
    layer: str = "L3",
    as_of: str = "2026-12-08T18:00:00Z",
    provenance_class: str = PROVENANCE_FIXTURE_REPLAY,
    model_state: str = "RANGE_SEED_ONLY",
    quality: str = "OK",
) -> ModelSnapshot:
    return ModelSnapshot(
        instrument_id=instrument_id,
        model_id=model_id,
        model_version=model_version,
        model_runtime_version="III.3",
        layer=layer,
        as_of=as_of,
        data_cutoff=as_of,
        model_state=model_state,
        sub_states=(),
        directional_state={"model_declares_direction": False},
        structural_levels=(),
        setup_eligibility={"eligible": None},
        quality=quality,
        warnings=(),
        no_go=(),
        evidence_refs=(),
        explanation_facts=(),
        output_hash="0" * 16,
        snapshot_id=f"{model_id}@{model_version}:{as_of}",
        snapshot_digest="sha256:" + "a" * 64,
        input_bar_count=12,
        input_digest="sha256:" + "b" * 64,
        source_provenance="fake_alpha",
        limitations=("COORDINATE_PROJECTION_NOT_APPLIED",),
        seed=None,
        provenance_class=provenance_class,
    )


@pytest.fixture()
def sqlite_url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'ba55.db').as_posix()}"


@pytest.fixture()
def migrated(sqlite_url: str):
    """A migrated database plus the gateway and connection that own it."""

    engine = create_engine(sqlite_url, future=True)
    connection = engine.connect()
    gateway = SqlAlchemyPersistenceGateway(connection)
    outcome = gateway.apply_migrations()
    connection.commit()
    yield sqlite_url, gateway, connection, outcome
    connection.close()
    engine.dispose()


def _mounted(composition) -> TestClient:
    app = FastAPI()
    app.include_router(create_ask_router(bundle=composition.ask))
    app.include_router(
        create_market_router(
            feed=composition.feed, authentication=composition.authentication
        )
    )
    app.include_router(create_models_router(composition=composition))
    app.include_router(create_application_router(composition=composition))
    install_security(app, settings=composition.security)
    install_error_envelopes(app)
    return TestClient(app)


# ---------------------------------------------------------------------------
# A. operating profiles
# ---------------------------------------------------------------------------


def test_profile_permissions_are_fixed_values() -> None:
    development = rules_for(OperatingProfile.DEVELOPMENT)
    assert development.durable_persistence_required is False
    assert development.in_memory_persistence_permitted is True
    assert development.dev_operator_permitted is True
    assert development.dev_credential_logging_permitted is True

    staging = rules_for(OperatingProfile.PRIVATE_STAGING)
    assert staging.durable_persistence_required is True
    assert staging.in_memory_persistence_permitted is False
    assert staging.dev_operator_permitted is False
    assert staging.dev_credential_logging_permitted is False
    assert staging.canonical_corpus_required is True
    assert staging.synthetic_corpus_permitted is False
    assert staging.deployment_authorized is True

    operation = rules_for(OperatingProfile.PRIVATE_OPERATION)
    assert operation.deployment_authorized is False

    production = rules_for(OperatingProfile.PRODUCTION)
    assert production.deployment_authorized is False
    for gate in ("EV-GATE-01", "EV-GATE-07", "EV-GATE-09", "BG-C:BLOCKED"):
        assert gate in production.blocked_reasons


def test_profile_resolution_from_environment() -> None:
    assert (
        profile_from_environment({"ENVIRONMENT": "dev"}) is OperatingProfile.DEVELOPMENT
    )
    # The legacy compose file sets ENVIRONMENT=prod: unchanged behaviour.
    assert (
        profile_from_environment({"ENVIRONMENT": "prod"}) is OperatingProfile.PRODUCTION
    )
    assert (
        profile_from_environment(
            {"ENVIRONMENT": "prod", "CEREBUS_PROFILE": "PRIVATE_STAGING"}
        )
        is OperatingProfile.PRIVATE_STAGING
    )
    with pytest.raises(UnknownOperatingProfile):
        profile_from_environment({"CEREBUS_PROFILE": "staging-ish"})


# ---------------------------------------------------------------------------
# B. durable composition
# ---------------------------------------------------------------------------


def test_private_staging_requires_a_database_url() -> None:
    with pytest.raises(ProfileConfigurationError) as exc:
        build_app_composition(profile="PRIVATE_STAGING", environ={})
    assert exc.value.code == "DATABASE_URL_REQUIRED"


def test_private_staging_forbids_the_synthetic_corpus(migrated) -> None:
    url, _, _, _ = migrated
    with pytest.raises(ProfileConfigurationError) as exc:
        build_app_composition(
            profile="PRIVATE_STAGING", database_url=url, corpus_mode="SYNTHETIC_DEMO"
        )
    assert exc.value.code == "SYNTHETIC_CORPUS_FORBIDDEN"


def test_private_staging_composes_durable_stores(migrated) -> None:
    url, _, _, _ = migrated
    composition = build_app_composition(
        profile="PRIVATE_STAGING", database_url=url, environ={}
    )
    assert composition.rules.durable_persistence_required is True
    assert composition.database is not None
    assert composition.database.status == "READY"
    assert composition.snapshots_durable is True
    assert isinstance(composition.snapshots, SqlGovernedSnapshotStore)
    assert composition.observations_durable is True
    assert isinstance(composition.generation_store, SqlCorpusGenerationStore)
    # No automatically generated operator and no logged credential.
    assert composition.dev_token == ""
    assert composition.store.get_user  # durable port, not the memory gateway
    assert not isinstance(composition.store, InMemoryPersistenceGateway)
    composition.database.close()


def test_development_keeps_the_in_memory_composition() -> None:
    composition = build_app_composition(profile="DEVELOPMENT", environ={})
    assert isinstance(composition.snapshots, GovernedSnapshotStore)
    assert composition.snapshots_durable is False
    assert composition.dev_token
    assert composition.readiness()["status"] == "READY"
    assert composition.readiness()["dependencies"]["authentication"]["status"] == "READY"


def test_unreachable_database_fails_closed_without_memory_fallback() -> None:
    composition = build_app_composition(
        profile="PRIVATE_STAGING",
        database_url="postgresql+psycopg2://nobody:nobody@127.0.0.1:1/none",
        environ={},
    )
    assert composition.database is not None
    assert composition.database.status == "UNAVAILABLE"
    assert isinstance(composition.store, UnavailablePersistenceGateway)
    with pytest.raises(PersistenceUnavailable):
        composition.store.find_session_by_token_digest("0" * 64)
    readiness = composition.readiness()
    assert readiness["status"] == "DEGRADED"
    assert readiness["dependencies"]["persistence"]["status"] == "UNAVAILABLE"
    assert readiness["dependencies"]["authentication"]["status"] == "UNAVAILABLE"


def test_database_runtime_recovers_from_an_interruption(sqlite_url: str) -> None:
    runtime = DatabaseRuntime(url=sqlite_url)
    assert runtime.connect() is False  # no migrations applied yet
    assert runtime.status == "SCHEMA_BEHIND"
    runtime.apply_migrations()
    assert runtime.connect() is True
    assert runtime.status == "READY"
    runtime.connection.close()  # simulate a dropped connection
    assert runtime.recover() is True
    assert runtime.status == "READY"
    assert runtime.ping() is True
    runtime.close()
    assert runtime.status_payload()["connected"] is False
    assert "sqlite" in runtime.status_payload()["engine"]


# ---------------------------------------------------------------------------
# C. migrations
# ---------------------------------------------------------------------------


def test_migrations_apply_once_and_are_repeat_safe(migrated) -> None:
    url, gateway, _, outcome = migrated
    assert outcome == "APPLIED"
    assert gateway.check_compatibility() == "OK"
    assert gateway.apply_migrations() == "CURRENT"
    versions = [(item.version, item.identity) for item in discover_migrations()]
    assert [version for version, _ in versions] == [1, 2, 3, 4, 5, 6, 7]
    assert dict(versions)[5] == "005_corpus_generation"
    assert dict(versions)[6] == "006_model_snapshots"
    assert dict(versions)[7] == "007_market_observations"
    assert all(
        migration.postgresql_only is False
        for migration in discover_migrations()
        if migration.version >= 4
    )


def test_migrations_are_never_an_import_side_effect(sqlite_url: str) -> None:
    engine = create_engine(sqlite_url, future=True)
    connection = engine.connect()
    gateway = SqlAlchemyPersistenceGateway(connection)
    # Importing the modules above applied nothing.
    assert gateway.check_compatibility() == "BEHIND"
    connection.close()
    engine.dispose()


# ---------------------------------------------------------------------------
# D. durable operator authentication
# ---------------------------------------------------------------------------


def test_operator_session_survives_restart_and_revocation_is_durable(migrated) -> None:
    url, gateway, connection, _ = migrated
    receipt, token = provision_operator(gateway, role="RESEARCH_ADMIN", ttl_minutes=30)
    connection.commit()

    authentication = ForgeAuthenticationService(gateway)
    principal = authentication.authenticate_bearer(f"Bearer {token}")
    assert principal.authenticated is True
    assert principal.forge_user_id == receipt.user_id
    # Only the digest is persisted.
    assert token not in str(gateway.get_session(receipt.session_id))

    # -- restart: a brand new engine/connection sees the same session ------
    engine = create_engine(url, future=True)
    restarted_connection = engine.connect()
    restarted = SqlAlchemyPersistenceGateway(restarted_connection)
    restarted_auth = ForgeAuthenticationService(restarted)
    assert restarted_auth.authenticate_bearer(f"Bearer {token}").authenticated is True

    # -- revoke ------------------------------------------------------------
    revoke_session_by_token(restarted, token)
    restarted_connection.commit()
    with pytest.raises(AuthenticationFailure):
        restarted_auth.authenticate_bearer(f"Bearer {token}")

    # -- restart again: the revocation is still effective ------------------
    engine2 = create_engine(url, future=True)
    connection2 = engine2.connect()
    gateway2 = SqlAlchemyPersistenceGateway(connection2)
    with pytest.raises(AuthenticationFailure):
        ForgeAuthenticationService(gateway2).authenticate_bearer(f"Bearer {token}")
    connection2.close()
    engine2.dispose()
    restarted_connection.close()
    engine.dispose()


def test_operator_session_lifetime_is_bounded(migrated) -> None:
    _, gateway, _, _ = migrated
    with pytest.raises(OperatorProvisionError) as exc:
        provision_operator(gateway, ttl_minutes=0)
    assert exc.value.code == "TTL_OUT_OF_BOUNDS"
    with pytest.raises(OperatorProvisionError):
        provision_operator(gateway, ttl_minutes=100_000)


def test_expired_session_is_refused(migrated) -> None:
    _, gateway, connection, _ = migrated
    user = ForgeUser.create(roles=frozenset({IdentityRole.RESEARCH_ADMIN}))
    gateway.create_user(user)
    connection.commit()
    clock = [datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)]
    authentication = ForgeAuthenticationService(gateway, clock=lambda: clock[0])
    issued = authentication.open_session(user, ttl=timedelta(minutes=30))
    connection.commit()
    assert authentication.authenticate_bearer(f"Bearer {issued.bearer_token}").authenticated
    clock[0] = clock[0] + timedelta(hours=1)  # past the bounded lifetime
    with pytest.raises(AuthenticationFailure):
        authentication.authenticate_bearer(f"Bearer {issued.bearer_token}")


def test_private_profile_creates_no_default_operator(migrated) -> None:
    url, gateway, connection, _ = migrated
    composition = build_app_composition(
        profile="PRIVATE_STAGING", database_url=url, environ={}
    )
    assert composition.dev_token == ""
    with connection.begin_nested():
        rows = connection.exec_driver_sql(
            "SELECT COUNT(*) FROM forge_users"
        ).scalar()
    assert rows == 0
    composition.database.close()


# ---------------------------------------------------------------------------
# E. snapshot persistence and retention
# ---------------------------------------------------------------------------


def test_in_memory_snapshot_publication_is_idempotent_and_conflict_checked() -> None:
    store = GovernedSnapshotStore()
    first = _snapshot()
    assert store.publish(first) is first
    assert store.publish(_snapshot()).snapshot_id == first.snapshot_id
    conflicting = _snapshot()
    object.__setattr__(conflicting, "snapshot_digest", "sha256:" + "c" * 64)
    with pytest.raises(SnapshotIdentityConflict):
        store.publish(conflicting)


def test_in_memory_retention_removes_expired_entries_from_every_index() -> None:
    store = GovernedSnapshotStore(max_history=2)
    early = _snapshot(as_of="2026-12-08T10:00:00Z")
    middle = _snapshot(as_of="2026-12-08T11:00:00Z")
    latest = _snapshot(as_of="2026-12-08T12:00:00Z")
    for item in (early, middle, latest):
        store.publish(item)
    assert store.is_expired(early.snapshot_id) is True
    assert store.by_id(early.snapshot_id) is None, "expired snapshot must not be reachable"
    assert store.latest("XAUUSD").snapshot_id == latest.snapshot_id
    assert [item.snapshot_id for item in store.history("XAUUSD")] == [
        middle.snapshot_id,
        latest.snapshot_id,
    ]


def test_durable_snapshot_survives_restart(migrated) -> None:
    url, _, connection, _ = migrated
    store = SqlGovernedSnapshotStore(connection)
    store.verify_ready()
    published = store.publish(_snapshot())
    connection.commit()

    engine = create_engine(url, future=True)
    restarted_connection = engine.connect()
    restarted = SqlGovernedSnapshotStore(restarted_connection)
    restored = restarted.by_id(published.snapshot_id)
    assert restored is not None
    assert restored.snapshot_digest == published.snapshot_digest
    assert restored.output_hash == published.output_hash
    assert restored.provenance_class == PROVENANCE_FIXTURE_REPLAY
    assert restarted.instruments() == ("XAUUSD",)
    restarted_connection.close()
    engine.dispose()


def test_durable_retention_marks_expired_rows_and_keeps_history(migrated) -> None:
    _, _, connection, _ = migrated
    store = SqlGovernedSnapshotStore(connection, max_history=2)
    store.verify_ready()
    early = store.publish(_snapshot(as_of="2026-12-08T10:00:00Z"))
    store.publish(_snapshot(as_of="2026-12-08T11:00:00Z"))
    latest = store.publish(_snapshot(as_of="2026-12-08T12:00:00Z"))
    connection.commit()

    assert store.by_id(early.snapshot_id) is None
    assert store.latest("XAUUSD").snapshot_id == latest.snapshot_id
    # The row is retained for audit; it is simply not served.
    assert store.count(include_expired=True) == 3
    assert store.count() == 2


# ---------------------------------------------------------------------------
# F. historical intelligence correctness
# ---------------------------------------------------------------------------


def _seeded_store() -> GovernedSnapshotStore:
    store = GovernedSnapshotStore()
    store.publish(_snapshot(as_of="2026-12-08T10:00:00Z", model_state="EARLY"))
    store.publish(_snapshot(as_of="2026-12-08T18:00:00Z", model_state="LATE"))
    return store


def test_historical_resolution_returns_the_requested_checkpoint() -> None:
    store = _seeded_store()
    resolution = store.resolve(
        instrument_id="XAUUSD", as_of="2026-12-08T12:00:00Z", historical=True
    )
    assert resolution.found is True
    assert resolution.snapshot.model_state == "EARLY"


def test_missing_instrument_is_not_substituted() -> None:
    store = _seeded_store()
    for instrument in ("SPX", "ETHUSD"):
        resolution = store.resolve(instrument_id=instrument, historical=True)
        assert resolution.code == RESOLUTION_NO_SNAPSHOT_FOR_INSTRUMENT


def test_unknown_snapshot_and_version_mismatch_are_refused() -> None:
    store = _seeded_store()
    assert (
        store.resolve(instrument_id="XAUUSD", snapshot_id="NOPE").code
        == RESOLUTION_UNKNOWN_SNAPSHOT_ID
    )
    assert (
        store.resolve(
            instrument_id="XAUUSD",
            snapshot_id=_snapshot(as_of="2026-12-08T10:00:00Z").snapshot_id,
            model_version="V2",
        ).code
        == RESOLUTION_MODEL_VERSION_MISMATCH
    )
    assert (
        store.resolve(
            instrument_id="XAUUSD",
            snapshot_id=_snapshot(as_of="2026-12-08T10:00:00Z").snapshot_id,
        ).code
        == "FOUND"
    )


def test_instrument_mismatch_on_an_explicit_snapshot_is_refused() -> None:
    store = _seeded_store()
    resolution = store.resolve(
        instrument_id="ETHUSD",
        snapshot_id=_snapshot(as_of="2026-12-08T10:00:00Z").snapshot_id,
    )
    assert resolution.code == RESOLUTION_INSTRUMENT_MISMATCH


def test_future_snapshot_relative_to_a_cutoff_is_refused() -> None:
    store = _seeded_store()
    resolution = store.resolve(
        instrument_id="XAUUSD", as_of="2026-12-08T09:00:00Z", historical=True
    )
    assert resolution.code == RESOLUTION_HISTORICAL_UNAVAILABLE
    current = store.resolve(instrument_id="XAUUSD", as_of="2026-12-08T09:00:00Z")
    assert current.code == RESOLUTION_FUTURE_SNAPSHOT


def test_multiple_generations_resolve_by_cutoff() -> None:
    store = _seeded_store()
    first = store.resolve(
        instrument_id="XAUUSD",
        model_version="V1",
        as_of="2026-12-08T11:00:00Z",
        historical=True,
    )
    second = store.resolve(
        instrument_id="XAUUSD",
        model_version="V1",
        as_of="2026-12-08T19:00:00Z",
        historical=True,
    )
    assert first.snapshot.snapshot_id != second.snapshot.snapshot_id
    assert (first.snapshot.model_state, second.snapshot.model_state) == ("EARLY", "LATE")


def test_provider_read_never_returns_the_latest_for_a_historical_request() -> None:
    from app.forge.intelligence_api.requests import HistoricalRequest
    from app.forge.model_runtime.contract import Layer

    store = _seeded_store()
    provider = MaterializedSnapshotProvider(store=store)
    context = provider.context_for("XAUUSD", as_of="2026-12-08T12:00:00Z")
    assert context is not None and context.as_of == "2026-12-08T10:00:00Z"

    request = HistoricalRequest(
        instrument_id="XAUUSD",
        model_id=XAU_MODEL_ID,
        model_version="V1",
        layer=Layer.L3,
        as_of=context.as_of,
        data_cutoff=context.data_cutoff,
        calculation_version="III.3",
        retention_acknowledged=True,
    )
    ref = provider.read(request, context)
    assert ref.request_kind == "HISTORICAL"
    assert ref.snapshot_id == _snapshot(as_of="2026-12-08T10:00:00Z").snapshot_id
    assert ref.view == "EARLY"
    assert ref.refusal == ""


def test_provider_refuses_an_unnamed_instrument() -> None:
    provider = MaterializedSnapshotProvider(store=_seeded_store())
    assert provider.default_instrument() is None
    assert provider.context_for(None) is None

    plan = interpret("What structural levels are defined by the gold game model on XAUUSD?")
    assert instrument_from_plan(plan) == "XAUUSD"


def test_fixture_snapshot_cannot_serve_a_current_market_request() -> None:
    store = _seeded_store()
    provider = MaterializedSnapshotProvider(store=store)
    context = provider.context_for("XAUUSD")
    assert context is not None
    assert context.snapshot_synthetic is True
    assert context.current_admissible is False

    plan = interpret("What state is Gold in right now?")
    route = route_intelligence(plan, context, provider)
    assert route.refusals, "a fixture state must not answer as current"
    assert route.refusals[0].detail == "CURRENT_MARKET_NOT_ADMISSIBLE"
    assert route.refs[0].view == "UNAVAILABLE"


def test_qualified_live_context_is_admissible() -> None:
    context = SnapshotContext(
        instrument_id="XAUUSD",
        model_id=XAU_MODEL_ID,
        model_version="V1",
        as_of="2026-12-08T18:00:00Z",
        data_cutoff="2026-12-08T18:00:00Z",
        calculation_version="III.3",
        provider_configured=True,
        provider_qualified=True,
        observation_current=True,
        observation_fresh=True,
        snapshot_synthetic=False,
        snapshot_provenance_class=PROVENANCE_QUALIFIED_LIVE,
    )
    assert context.current_admissible is True
    unqualified = SnapshotContext(
        **{**context.__dict__, "provider_qualified": False}
    )
    assert unqualified.current_admissible is False


# ---------------------------------------------------------------------------
# G. durable corpus generation
# ---------------------------------------------------------------------------


def _sources(digest: str = "sha256:" + "d" * 64) -> tuple[CorpusSource, ...]:
    return (
        CorpusSource(path="corpus/a.md", content_digest=digest, byte_size=10),
        CorpusSource(path="corpus/b.md", content_digest="sha256:" + "e" * 64, byte_size=20),
    )


def _generation(sources, index_hash: str = "IDX1"):
    return build_generation(
        mode="CANONICAL_LOCAL_RESEARCH",
        sources=sources,
        index_hash=index_hash,
        evidence_count=10,
        claim_count=10,
        model_count=7,
    )


def test_corpus_generation_is_idempotent_and_preserves_history() -> None:
    store = InMemoryCorpusGenerationStore()
    sources = _sources()
    first = _generation(sources)
    outcome = publish_generation(store, generation=first, sources=sources)
    assert outcome.outcome == GENERATION_NEW
    assert manifest_digest(sources) == first.manifest_sha256

    repeat = publish_generation(store, generation=first, sources=sources)
    assert repeat.outcome == GENERATION_IDEMPOTENT
    assert len(store.history("CANONICAL_LOCAL_RESEARCH")) == 1

    changed = _sources("sha256:" + "f" * 64)
    second = _generation(changed)
    outcome = publish_generation(store, generation=second, sources=changed)
    assert outcome.outcome == GENERATION_NEW
    assert outcome.previous_generation_id == first.generation_id
    assert outcome.drift == ("corpus/a.md",)
    history = store.history("CANONICAL_LOCAL_RESEARCH")
    assert [item.publication_state for item in history] == ["SUPERSEDED", "PUBLISHED"]
    # The first generation's source rows are untouched.
    assert store.sources_for(first.generation_id)[0].content_digest == "sha256:" + "d" * 64


def test_durable_corpus_generation_round_trip(migrated) -> None:
    url, _, connection, _ = migrated
    store = SqlCorpusGenerationStore(connection)
    sources = _sources()
    first = _generation(sources)
    assert publish_generation(store, generation=first, sources=sources).outcome == GENERATION_NEW
    connection.commit()

    engine = create_engine(url, future=True)
    restarted_connection = engine.connect()
    restarted = SqlCorpusGenerationStore(restarted_connection)
    latest = restarted.latest("CANONICAL_LOCAL_RESEARCH")
    assert latest is not None and latest.generation_id == first.generation_id
    assert latest.evidence_count == 10
    assert restarted.sources_for(first.generation_id)[0].path == "corpus/a.md"
    # Re-publishing is a no-op, not a duplicate row.
    assert (
        publish_generation(restarted, generation=first, sources=sources).outcome
        == GENERATION_IDEMPOTENT
    )
    restarted_connection.close()
    engine.dispose()


def test_composition_records_a_generation_for_the_real_corpus() -> None:
    composition = build_app_composition(profile="DEVELOPMENT", environ={})
    assert composition.generation is not None
    assert composition.generation.evidence_count >= 10
    assert composition.generation.source_count >= 10
    assert composition.generation_outcome["outcome"] in {"NEW", "IDEMPOTENT"}
    recorded = composition.generation_store.sources_for(composition.generation.generation_id)
    assert recorded, "source digests must be recorded with the generation"


# ---------------------------------------------------------------------------
# H. market observation persistence
# ---------------------------------------------------------------------------


def _bar(open_time: datetime, close_price: str = "2650.10"):
    from decimal import Decimal

    from app.forge.market_data.bars import Bar, Finality, ProvenanceKind

    return Bar(
        instrument_id="XAUUSD",
        timeframe="M5",
        open_time=open_time,
        close_time=open_time + timedelta(minutes=5),
        open=Decimal("2650.00"),
        high=Decimal("2651.00"),
        low=Decimal("2649.00"),
        close=Decimal(close_price),
        volume=Decimal("10"),
        provider="fake_alpha",
        finality=Finality.FINAL,
        source_timestamp=open_time + timedelta(minutes=5),
        quality_flags=frozenset(),
        provenance=ProvenanceKind.FIXTURE if hasattr(ProvenanceKind, "FIXTURE") else None,
        source_ref=None,
    )


def test_observations_are_idempotent_and_revised_not_overwritten(migrated) -> None:
    _, _, connection, _ = migrated
    store = SqlObservationStore(connection)
    opened = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
    first = record_from_bar(_bar(opened), provenance_class=PROVENANCE_FIXTURE_REPLAY)
    applied = store.ingest(first)
    assert applied.outcome == "APPLIED"
    assert store.ingest(first).outcome == "DEDUPLICATED"

    revised = record_from_bar(
        _bar(opened, close_price="2650.90"), provenance_class=PROVENANCE_FIXTURE_REPLAY
    )
    outcome = store.ingest(revised)
    assert outcome.outcome == "REVISED"
    assert outcome.revision == 2
    connection.commit()
    # One served row per open time — the newest revision — and both rows stored.
    series = store.series(instrument_id="XAUUSD", timeframe="M5")
    assert len(series) == 1 and series[0].close_price == "2650.90"
    assert store.count() == 2


def test_observations_refuse_future_data_and_provenance_laundering(migrated) -> None:
    _, _, connection, _ = migrated
    store = SqlObservationStore(connection)
    opened = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
    record = record_from_bar(_bar(opened), provenance_class=PROVENANCE_FIXTURE_REPLAY)
    with pytest.raises(ObservationRejected) as exc:
        store.ingest(record, as_of="2026-12-08T09:00:00Z")
    assert exc.value.code == "FUTURE_OBSERVATION"

    with pytest.raises(ObservationRejected) as exc:
        record_from_bar(_bar(opened), provenance_class=PROVENANCE_QUALIFIED_LIVE)
    assert exc.value.code == "FIXTURE_TO_LIVE_PROMOTION_FORBIDDEN"
    assert store.count() == 0


def test_observations_reject_an_unregistered_instrument(migrated) -> None:
    _, _, connection, _ = migrated
    store = SqlObservationStore(connection)
    bar = _bar(datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc))
    unknown = type(bar)(**{**bar.__dict__, "instrument_id": "ZZZZZZ"})
    with pytest.raises(ObservationRejected) as exc:
        record_from_bar(unknown, provenance_class=PROVENANCE_FIXTURE_REPLAY)
    assert exc.value.code == "UNSUPPORTED_INSTRUMENT"


# ---------------------------------------------------------------------------
# I. security controls
# ---------------------------------------------------------------------------


def _security_app(settings: SecuritySettings) -> TestClient:
    app = FastAPI()

    @app.get("/webhook")
    def webhook():  # pragma: no cover - admitted or refused before the handler
        return {"ok": True}

    @app.post("/forge/v1/echo")
    def echo(payload: dict):
        return {"ok": True, "keys": sorted(payload)}

    install_security(app, settings=settings)
    install_error_envelopes(app)
    return TestClient(app)


def test_legacy_surfaces_are_not_admitted_in_a_private_profile() -> None:
    client = _security_app(SecuritySettings(admit_legacy_surfaces=False))
    assert client.get("/webhook").status_code == 404
    development = _security_app(SecuritySettings(admit_legacy_surfaces=True))
    assert development.get("/webhook").status_code == 200


def test_body_bound_rate_limit_and_security_headers() -> None:
    client = _security_app(
        SecuritySettings(max_body_bytes=64, rate_limit_per_minute=2)
    )
    too_big = client.post("/forge/v1/echo", json={"a": "x" * 200})
    assert too_big.status_code == 413

    headers = {"Content-Length": "2"}
    first = client.post("/forge/v1/echo", json={}, headers=headers)
    assert first.status_code == 200
    assert first.headers["X-Content-Type-Options"] == "nosniff"
    assert first.headers["X-Frame-Options"] == "DENY"
    assert first.headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in first.headers["Content-Security-Policy"]
    assert client.post("/forge/v1/echo", json={}).status_code == 200
    limited = client.post("/forge/v1/echo", json={})
    assert limited.status_code == 429
    assert limited.headers["Retry-After"]


def test_streamed_oversized_request_is_rejected_without_content_length() -> None:
    """The body bound is enforced on the actual received body.  A streamed
    (chunked) request with no Content-Length that exceeds the bound is
    refused with 413; a missing header is never treated as a small body."""
    client = _security_app(SecuritySettings(max_body_bytes=32, rate_limit_per_minute=0))
    response = client.post("/forge/v1/echo", content=iter([b"x" * 40, b"y" * 40]))
    assert response.status_code == 413
    assert response.json()["code"] == "PAYLOAD_TOO_LARGE"


def test_request_without_content_length_is_served_when_small() -> None:
    """A request with no Content-Length and a small body is served normally."""
    client = _security_app(SecuritySettings(max_body_bytes=64, rate_limit_per_minute=0))
    response = client.post(
        "/forge/v1/echo",
        content=iter([b"{}"]),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 200, response.text


def test_spoofed_forwarding_headers_do_not_bypass_rate_limits() -> None:
    """X-Forwarded-For is honored only from a trusted ingress proxy.  An
    untrusted client that spoofs forwarding headers is rate-limited by its
    own direct address, so spoofing neither bypasses nor shifts the limit."""
    client = _security_app(
        SecuritySettings(max_body_bytes=1_048_576, rate_limit_per_minute=2)
    )
    for index in range(3):
        response = client.post(
            "/forge/v1/echo",
            json={},
            headers={"X-Forwarded-For": f"10.0.0.{index}"},
        )
        if index < 2:
            assert response.status_code == 200
        else:
            assert response.status_code == 429
            assert response.headers["Retry-After"]


def test_composition_security_settings_follow_the_profile() -> None:
    development = build_app_composition(profile="DEVELOPMENT", environ={})
    assert development.security.admit_legacy_surfaces is True
    staging = build_app_composition(
        profile="PRIVATE_STAGING",
        database_url="postgresql+psycopg2://nobody:nobody@127.0.0.1:1/none",
        environ={},
    )
    assert staging.security.admit_legacy_surfaces is False


# ---------------------------------------------------------------------------
# J. application surface over the durable composition
# ---------------------------------------------------------------------------


def test_durable_composition_serves_all_four_surfaces_with_one_session(migrated) -> None:
    url, _, connection, _ = migrated
    composition = build_app_composition(
        profile="PRIVATE_STAGING", database_url=url, environ={}
    )
    receipt, token = provision_operator(
        composition.database.gateway, role="RESEARCH_ADMIN", ttl_minutes=30
    )
    connection.commit()
    client = _mounted(composition)
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/forge/v1/models", headers=headers).status_code == 200
    assert client.get("/forge/v1/research", headers=headers).status_code == 200
    markets = client.get("/forge/v1/markets", headers=headers)
    assert markets.status_code == 200
    ask = client.post(
        "/forge/v1/ask",
        json={"query": "What does the canonical evidence say about the gold range?"},
        headers=headers,
    )
    assert ask.status_code in {200, 422}, ask.text[:200]

    # Revocation closes every surface, including after a restart.
    assert client.post("/forge/v1/session/revoke", headers=headers).status_code == 200
    for path in ("/forge/v1/models", "/forge/v1/research", "/forge/v1/markets"):
        assert client.get(path, headers=headers).status_code == 401
    composition.database.close()

    restarted = build_app_composition(
        profile="PRIVATE_STAGING", database_url=url, environ={}
    )
    client2 = _mounted(restarted)
    assert client2.get("/forge/v1/models", headers=headers).status_code == 401
    restarted.database.close()


def test_readiness_reports_each_dependency_and_never_a_secret(migrated) -> None:
    url, _, _, _ = migrated
    composition = build_app_composition(
        profile="PRIVATE_STAGING", database_url=url, environ={}
    )
    client = _mounted(composition)
    response = client.get("/forge/v1/application/readiness")
    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "READY"
    dependencies = body["dependencies"]
    assert dependencies["persistence"]["status"] == "READY"
    assert dependencies["persistence"]["durable"] is True
    # The engine is reported as it is: this composition is durable SQLite, and
    # readiness must not claim PostgreSQL.
    assert dependencies["authentication"]["source"] == "sqlite"
    assert dependencies["corpus"]["status"] == "READY"
    assert dependencies["snapshots"]["durable"] is True
    assert dependencies["inference"]["mode"] == InferenceMode.DETERMINISTIC_LOCAL.value
    # No URL, password or token in the payload.
    serialized = response.text
    assert "password" not in serialized.lower()
    assert "@" not in serialized
    composition.database.close()


def test_readiness_is_degraded_when_persistence_is_unavailable() -> None:
    composition = build_app_composition(
        profile="PRIVATE_STAGING",
        database_url="postgresql+psycopg2://nobody:nobody@127.0.0.1:1/none",
        environ={},
    )
    client = _mounted(composition)
    response = client.get("/forge/v1/application/readiness")
    assert response.status_code == 503
    assert response.json()["dependencies"]["persistence"]["status"] == "UNAVAILABLE"


def test_profile_route_requires_a_session(migrated) -> None:
    url, _, _, _ = migrated
    composition = build_app_composition(
        profile="PRIVATE_STAGING", database_url=url, environ={}
    )
    client = _mounted(composition)
    assert client.get("/forge/v1/application/profile").status_code == 401
    receipt, token = provision_operator(composition.database.gateway, role="RESEARCH_ADMIN")
    composition.database.connection.commit()
    body = client.get(
        "/forge/v1/application/profile",
        headers={"Authorization": f"Bearer {token}"},
    ).json()
    assert body["profile"]["profile"] == "PRIVATE_STAGING"
    assert body["deployment_authorized"] is True
    composition.database.close()


# ---------------------------------------------------------------------------
# K. inference boundary
# ---------------------------------------------------------------------------


def test_inference_boundary_defaults_to_local_and_refuses_unapproved_modes() -> None:
    boundary = resolve_inference_boundary({})
    assert boundary.mode is InferenceMode.DETERMINISTIC_LOCAL
    assert boundary.external_network_permitted is False

    synthetic = resolve_inference_boundary({"CEREBUS_INFERENCE_MODE": "SYNTHETIC_PROVIDER"})
    assert synthetic.carries_protected_material is False
    assert synthetic.authorized is False

    with pytest.raises(InferenceConfigurationError):
        resolve_inference_boundary({"CEREBUS_INFERENCE_MODE": "AUTHORIZED_PRIVATE"})
    with pytest.raises(InferenceConfigurationError):
        resolve_inference_boundary({"CEREBUS_INFERENCE_MODE": "NVIDIA_GUESS"})


# ---------------------------------------------------------------------------
# L. revoked-session semantics of the snapshot surface
# ---------------------------------------------------------------------------


def test_unauthorized_historical_access_is_refused(migrated) -> None:
    url, _, connection, _ = migrated
    composition = build_app_composition(
        profile="PRIVATE_STAGING", database_url=url, environ={}
    )
    composition.snapshots.verify_ready()
    composition.snapshots.publish(_snapshot(as_of="2026-12-08T10:00:00Z"))
    connection.commit()
    client = _mounted(composition)
    response = client.get(
        f"/forge/v1/models/{XAU_MODEL_ID}/snapshot",
        params={"as_of": "2026-12-08T12:00:00Z"},
    )
    assert response.status_code == 401
    composition.database.close()
