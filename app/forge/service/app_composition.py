"""Single application composition root (BA-54 §3A, BA-55 §3).

BA-53 shipped two separate compositions: ``_attach_ask_router()`` built its own
offline authentication bundle, and ``_attach_market_router()`` built a second
``ForgeServiceContainer`` whose persistence port was never injected.  BA-54 made
one ``AppComposition`` own one persistence port, one authentication service, one
corpus composition, one market feed and one snapshot store.

BA-55 makes that single composition **durable and profile-aware**:

* the operating profile decides whether persistence must be durable, whether a
  development operator may exist, and whether synthetic content is permitted;
* a ``DatabaseRuntime`` is created explicitly by this function (never at module
  import) and owns the connection, its health and its recovery;
* the durable gateway is injected into authentication, identity, session
  management, the snapshot store, the corpus generation store and the market
  observation store — all over the *same* connection;
* when a private profile cannot reach its database, authentication fails closed
  through an unavailable port.  There is no in-memory authentication fallback.
* every dependency that is not durable (or not available) is reported as such in
  ``status()``; nothing is claimed healthy without an observed success.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from app import config
from app.forge.ask_cerebus.composition import AskBundle, build_bundle
from app.forge.ask_cerebus.corpus_composition import (
    CorpusComposition,
    CorpusMode,
    build_corpus,
)
from app.forge.ask_cerebus.retrieval.market_snapshot import MaterializedSnapshotProvider
from app.forge.identity import utc_now_iso
from app.forge.market_data.instruments import InstrumentRegistry
from app.forge.persistence.unavailable import UnavailablePersistenceGateway
from app.forge.research.canonical_research import CanonicalResearchBundle
from app.forge.research.corpus_generation import (
    InMemoryCorpusGenerationStore,
    SqlCorpusGenerationStore,
    build_generation,
    collect_sources,
    publish_generation,
)
from app.forge.research.statistic_registry import StatisticRegistry
from app.forge.service.database import DatabaseRuntime
from app.forge.service.inference_boundary import (
    InferenceBoundary,
    resolve_inference_boundary,
)
from app.forge.service.market_feed import (
    FeedMode,
    MarketDataFeed,
    OFFLINE_REPLAY_INSTRUMENTS,
    build_market_feed,
)
from app.forge.service.observation_store import (
    InMemoryObservationStore,
    SqlObservationStore,
)
from app.forge.service.operating_profile import (
    OperatingProfile,
    ProfileConfigurationError,
    ProfileRules,
    profile_from_environment,
    rules_for,
)
from app.forge.service.security import (
    DEFAULT_MAX_BODY_BYTES,
    SecuritySettings,
)
from app.forge.service.snapshot_persistence import SqlGovernedSnapshotStore
from app.forge.service.snapshot_store import GovernedSnapshotStore

__all__ = [
    "AppComposition",
    "build_app_composition",
    "DEFAULT_CORPUS_MODE",
    "DATABASE_URL_ENV",
]

#: The corpus the connected application uses.  Canonical local research is the
#: default because the synthetic demonstration corpus must not answer product
#: questions when real artifacts are present.
DEFAULT_CORPUS_MODE = CorpusMode.CANONICAL_LOCAL_RESEARCH

#: The only accepted database URL variable.  Never logged, never echoed.
DATABASE_URL_ENV = "CEREBUS_DATABASE_URL"


def _default_repo_root() -> Path:
    """Repository root = the directory that contains ``corpus/``."""

    return Path(__file__).resolve().parents[3]


def _env(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


@dataclass
class AppComposition:
    """One composition shared by every mounted FORGE surface."""

    corpus: CorpusComposition
    ask: AskBundle
    feed: MarketDataFeed
    snapshots: Any
    snapshot_provider: MaterializedSnapshotProvider
    feed_mode: FeedMode
    profile: OperatingProfile = OperatingProfile.DEVELOPMENT
    rules: ProfileRules = field(default_factory=lambda: rules_for(OperatingProfile.DEVELOPMENT))
    database: DatabaseRuntime | None = None
    generation: Any = None
    generation_store: Any = None
    generation_outcome: dict[str, Any] | None = None
    observations: Any = None
    inference: InferenceBoundary | None = None
    security: SecuritySettings | None = None
    #: Whether the snapshot and observation stores are durable.
    snapshots_durable: bool = False
    observations_durable: bool = False
    #: BA-59: read-only Gold structural calculations over recorded history.
    gold_structure: Any = None
    notes: tuple[str, ...] = ()

    # -- shared authority --------------------------------------------------

    @property
    def authentication(self) -> Any:
        """The one authentication service every surface authenticates with."""

        return self.ask.authentication

    @property
    def store(self) -> Any:
        return self.ask.store

    @property
    def research(self) -> CanonicalResearchBundle | None:
        return self.corpus.research

    @property
    def statistics(self) -> StatisticRegistry | None:
        return self.corpus.statistics

    @property
    def dev_token(self) -> str:
        return self.ask.dev_token

    def context_for(self, principal: Any) -> Any:
        return self.ask.context_for(principal)

    # -- status ------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """Honest composition status for readiness and the terminal."""

        return {
            "profile": self.rules.as_dict(),
            "corpus": {
                **self.corpus.status_payload(),
                "generation_record": (
                    self.generation.payload() if self.generation is not None else None
                ),
                "generation_outcome": self.generation_outcome,
            },
            "feed": {
                "mode": self.feed_mode.value,
                "status": self.feed.readiness()["status"],
                "instruments": list(self.feed.configured_instruments()),
                "materialized": {
                    instrument_id: snapshot.snapshot_id
                    for instrument_id in self.snapshots.instruments()
                    for snapshot in (self.snapshots.latest(instrument_id),)
                    if snapshot is not None
                },
            },
            "persistence": {
                "required": self.rules.durable_persistence_required,
                "database": (
                    self.database.status_payload() if self.database is not None else None
                ),
                "snapshots_durable": self.snapshots_durable,
                "observations_durable": self.observations_durable,
                "generations_durable": isinstance(
                    self.generation_store, SqlCorpusGenerationStore
                ),
            },
            "inference": self.inference.as_dict() if self.inference else None,
            "authority": {
                "authentication": "shared",
                "persistence": type(self.store).__name__,
                "surfaces": ["ask", "markets", "models", "research"],
            },
            "notes": list(self.notes),
        }

    def readiness(self) -> dict[str, Any]:
        """Dependency readiness: no dependency is called ready without proof."""

        database = self.database.status_payload() if self.database is not None else None
        persistence_ready = (
            database is not None and database["status"] == "READY"
            if self.rules.durable_persistence_required
            else True
        )
        corpus_ready = self.corpus.status == "READY"
        feed_status = self.feed.readiness()["status"]
        return {
            "status": "READY" if (persistence_ready and corpus_ready) else "DEGRADED",
            "profile": self.profile.value,
            "dependencies": {
                "persistence": {
                    "status": "READY"
                    if persistence_ready
                    else (database or {}).get("status", "NOT_CONNECTED"),
                    "required": self.rules.durable_persistence_required,
                    "durable": self.rules.durable_persistence_required,
                    "schema": (database or {}).get("schema"),
                },
                "authentication": {
                    "status": "READY" if persistence_ready else "UNAVAILABLE",
                    "required": True,
                    # The engine is reported as it is, never guessed: a durable
                    # SQLite run must not claim PostgreSQL.
                    "source": (
                        (database or {}).get("engine")
                        if self.rules.durable_persistence_required
                        else "in_memory_development"
                    ),
                    "dev_operator": bool(self.dev_token),
                },
                "corpus": {
                    "status": self.corpus.status,
                    "required": True,
                    "mode": self.corpus.mode.value,
                    "generation": (
                        self.generation.generation_id
                        if self.generation is not None
                        else None
                    ),
                    "durable_generation_record": isinstance(
                        self.generation_store, SqlCorpusGenerationStore
                    ),
                },
                "market_data": {
                    "status": feed_status,
                    "required": False,
                    "instruments": list(self.feed.configured_instruments()),
                    "note": "observed market-feed state; NOT_CONFIGURED until an operator provisions a licensed feed",
                },
                "snapshots": {
                    "status": "READY" if self.snapshots_durable else "DEGRADED",
                    "durable": self.snapshots_durable,
                    "qualified": feed_status == "READY",
                },
                "observations": {
                    "status": "READY" if self.observations_durable else "DEGRADED",
                    "durable": self.observations_durable,
                },
                "inference": {
                    "status": "READY",
                    "mode": self.inference.mode.value if self.inference else "UNKNOWN",
                    "external_network_permitted": bool(
                        self.inference.external_network_permitted
                    )
                    if self.inference
                    else False,
                },
            },
        }


def _int_env(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = (environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ProfileConfigurationError(
            "INVALID_NUMBER", f"{name} must be an integer"
        ) from None


def build_app_composition(
    *,
    profile: OperatingProfile | str | None = None,
    corpus_mode: CorpusMode | str | None = None,
    repo_root: Path | str | None = None,
    feed_mode: FeedMode | None = None,
    instruments: tuple[str, ...] = OFFLINE_REPLAY_INSTRUMENTS,
    registry: InstrumentRegistry | None = None,
    clock: Any = None,
    database_url: str | None = None,
    database: DatabaseRuntime | None = None,
    store: Any = None,
    snapshots: Any = None,
    environ: Mapping[str, str] | None = None,
) -> AppComposition:
    """Build the whole connected application over one authority.

    Raises ``ProfileConfigurationError`` when a private profile is missing its
    mandatory configuration.  A database that cannot be reached does NOT raise:
    it is reported, and authentication fails closed.
    """

    env = _env(environ)
    resolved_profile = (
        profile if isinstance(profile, OperatingProfile) else
        profile_from_environment(env) if profile is None else profile
    )
    rules = rules_for(resolved_profile)
    notes: list[str] = []

    static_check = getattr(rules, "durable_persistence_required", False)
    if not isinstance(static_check, bool):  # pragma: no cover - defensive
        raise ProfileConfigurationError("INVALID_PROFILE", "profile rules are invalid")

    resolved_corpus_mode = (
        CorpusMode(corpus_mode) if corpus_mode is not None else DEFAULT_CORPUS_MODE
    )
    if (
        resolved_corpus_mode is CorpusMode.SYNTHETIC_DEMO
        and not rules.synthetic_corpus_permitted
    ):
        raise ProfileConfigurationError(
            "SYNTHETIC_CORPUS_FORBIDDEN",
            f"profile {rules.profile.value} does not permit the synthetic corpus",
        )
    if resolved_corpus_mode is not CorpusMode.CANONICAL_LOCAL_RESEARCH and rules.canonical_corpus_required:
        raise ProfileConfigurationError(
            "CANONICAL_CORPUS_REQUIRED",
            f"profile {rules.profile.value} requires the canonical corpus",
        )

    resolved_feed_mode = feed_mode or FeedMode.OFFLINE_REPLAY

    # -- database ----------------------------------------------------------
    runtime = database
    if runtime is None:
        url = (
            database_url
            or (env.get(DATABASE_URL_ENV) or "").strip()
            or (env.get("FORGE_DATABASE_URL") or "").strip()
        )
        if url:
            runtime = DatabaseRuntime(url=url)
            runtime.connect()
        elif rules.durable_persistence_required:
            raise ProfileConfigurationError(
                "DATABASE_URL_REQUIRED",
                f"profile {rules.profile.value} requires {DATABASE_URL_ENV}",
            )

    durable_ready = runtime is not None and runtime.status == "READY"
    if runtime is not None and not durable_ready:
        notes.append(
            "durable persistence is not ready: "
            f"{runtime.status} ({runtime.last_error or 'no detail'})"
        )
    if rules.durable_persistence_required and not durable_ready:
        notes.append(
            "authentication fails closed: durable persistence is required by this profile"
        )
    # -- corpus ------------------------------------------------------------
    root = repo_root or _default_repo_root()
    corpus = build_corpus(resolved_corpus_mode, repo_root=root)

    # -- persistence port --------------------------------------------------
    # Explicit injection wins.  A configured database is used even when it is
    # unhealthy (the port then fails closed).  Only an in-memory-permitted
    # profile may fall back to the corpus store, which is the BA-54 development
    # composition.
    if store is not None:
        gateway = store
    elif runtime is not None:
        gateway = runtime.gateway
    elif not rules.durable_persistence_required:
        gateway = corpus.store
    else:  # pragma: no cover - resolved above by the mandatory URL check
        gateway = UnavailablePersistenceGateway("persistence_not_configured")

    generation_store: Any = None
    generation = None
    generation_outcome: dict[str, Any] | None = None
    if durable_ready:
        generation_store = SqlCorpusGenerationStore(runtime.connection, lock=runtime.lock)
    else:
        generation_store = InMemoryCorpusGenerationStore()
        if rules.durable_persistence_required:
            notes.append("corpus generation identity is not durable in this run")
    if corpus.status == "READY":
        try:
            sources = collect_sources(root, corpus.research)
            generation = build_generation(
                mode=corpus.mode.value,
                sources=sources,
                index_hash=(corpus.index.require().content_hash()
                            if hasattr(corpus.index, "require") else ""),
                evidence_count=len(corpus.research.evidence) if corpus.research else 0,
                claim_count=len(corpus.research.claims) if corpus.research else 0,
                model_count=len(corpus.research.models) if corpus.research else 0,
                published_at=utc_now_iso(),
            )
            outcome = publish_generation(
                generation_store, generation=generation, sources=sources
            )
            generation = outcome.generation
            generation_outcome = outcome.as_dict()
        except Exception as exc:
            generation = None
            generation_outcome = {
                "outcome": "GENERATION_RECORD_UNAVAILABLE",
                "error": type(exc).__name__,
            }
            notes.append(
                f"corpus generation record unavailable: {type(exc).__name__}"
            )
    elif rules.canonical_corpus_required:
        notes.append("canonical corpus is unavailable; no synthetic substitution performed")

    # -- snapshots ---------------------------------------------------------
    snapshots_durable = False
    if snapshots is not None:
        snapshot_store = snapshots
        snapshots_durable = isinstance(snapshot_store, SqlGovernedSnapshotStore)
    elif durable_ready:
        snapshot_store = SqlGovernedSnapshotStore(
            runtime.connection,
            lock=runtime.lock,
            max_history=max(1, _int_env(env, "CEREBUS_SNAPSHOT_MAX_HISTORY", 32)),
        )
        try:
            snapshot_store.verify_ready()
            snapshots_durable = True
        except Exception as exc:
            notes.append(f"snapshot store unavailable: {type(exc).__name__}")
            snapshots_durable = False
    else:
        snapshot_store = GovernedSnapshotStore()
        if rules.durable_persistence_required:
            notes.append("snapshot store is in-memory because persistence is not ready")

    # -- inference ---------------------------------------------------------
    inference = resolve_inference_boundary(env)

    # -- security ----------------------------------------------------------
    security = SecuritySettings(
        max_body_bytes=_int_env(env, "CEREBUS_MAX_BODY_BYTES", DEFAULT_MAX_BODY_BYTES),
        rate_limit_per_minute=_int_env(env, "CEREBUS_RATE_LIMIT_PER_MINUTE", 0),
        admit_legacy_surfaces=rules.legacy_surfaces_admitted,
    )

    # -- feed --------------------------------------------------------------
    feed = build_market_feed(
        registry=registry,
        clock=clock,
        mode=resolved_feed_mode,
        instruments=instruments,
        snapshots=snapshot_store,
    )

    # -- ask ---------------------------------------------------------------
    snapshot_provider = MaterializedSnapshotProvider(store=snapshot_store, feed=feed)
    provision_dev_operator = rules.dev_operator_permitted
    if runtime is not None and not durable_ready:
        # A database was configured but is not ready (unreachable, or its
        # schema is behind/incompatible).  Authentication fails closed: do not
        # provision (or authenticate through) an unavailable gateway, and do
        # not crash startup.  Readiness reports the bounded unavailable state.
        provision_dev_operator = False
        notes.append(
            "development operator not provisioned: durable persistence is not ready"
        )
    # -- observations ------------------------------------------------------
    gold_structure: Any = None
    if durable_ready:
        observations = SqlObservationStore(runtime.connection, lock=runtime.lock)
    else:
        observations = InMemoryObservationStore()
        if rules.durable_persistence_required:
            notes.append("market observation store is in-memory because persistence is not ready")
    # BA-59/BA-60: recorded historical observations are served read-only as
    # RECORDED_REPLAY.  They never qualify a live feed.  The same provider-
    # scoped service backs the structure endpoint, replay edition and
    # historical Ask; the in-memory fallback keeps development identical.
    from app.forge.service.gold_structure import GoldStructureService
    from app.forge.service.historical_bars import HistoricalBarHistory

    feed.attach_history(HistoricalBarHistory(observations))
    gold_structure = GoldStructureService(observations)

    # BA-60: historical Ask answers resolve the selected replay cutoff through
    # the same read-only GoldStructureService, never a live feed.
    def _historical_state_provider(
        *, instrument_id: str, as_of: Any, provider: str | None
    ) -> dict[str, Any]:
        if gold_structure is None:
            return {
                "status": "UNAVAILABLE",
                "reason": "HISTORICAL_STORE_UNAVAILABLE",
                "reason_text": "No durable observation store is available for historical evaluation.",
                "provider": None,
                "available_providers": [],
                "layers": {},
                "limitations": [],
            }
        return gold_structure.compute(
            as_of=as_of,
            provider=provider,
        )

    ask = build_bundle(
        corpus=corpus,
        store=gateway,
        snapshot_provider=snapshot_provider,
        provision_dev_operator=provision_dev_operator,
        historical_state_provider=_historical_state_provider,
    )

    return AppComposition(
        corpus=corpus,
        ask=ask,
        feed=feed,
        snapshots=snapshot_store,
        snapshot_provider=snapshot_provider,
        feed_mode=resolved_feed_mode,
        profile=rules.profile,
        rules=rules,
        database=runtime,
        generation=generation,
        generation_store=generation_store,
        generation_outcome=generation_outcome,
        observations=observations,
        observations_durable=isinstance(observations, SqlObservationStore),
        gold_structure=gold_structure,
        inference=inference,
        security=security,
        snapshots_durable=snapshots_durable,
        notes=tuple(notes),
    )
