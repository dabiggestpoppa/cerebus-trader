"""Single application composition root (BA-54 §3A).

BA-53 shipped two separate compositions: ``_attach_ask_router()`` built its own
offline authentication bundle, and ``_attach_market_router()`` built a second
``ForgeServiceContainer`` whose persistence port was never injected.  The
development session used by Ask CEREBUS was therefore not demonstrably the one
the mounted market router accepted, and a revocation could not be shown to
invalidate both.

This module builds **one** object that owns:

* one persistence port,
* one authentication service,
* one corpus composition (and its published retrieval generation),
* one market feed and one governed snapshot store,
* one canonical research and statistic registry.

Ask, Markets, Models and Research are all attached over it, so a single session
reaches every surface and a single revocation closes every surface.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app import config
from app.forge.ask_cerebus.composition import AskBundle, build_bundle
from app.forge.ask_cerebus.corpus_composition import (
    CorpusComposition,
    CorpusMode,
    build_corpus,
)
from app.forge.ask_cerebus.retrieval.market_snapshot import MaterializedSnapshotProvider
from app.forge.market_data.instruments import InstrumentRegistry
from app.forge.research.canonical_research import CanonicalResearchBundle
from app.forge.research.statistic_registry import StatisticRegistry
from app.forge.service.market_feed import (
    FeedMode,
    MarketDataFeed,
    build_market_feed,
    OFFLINE_REPLAY_INSTRUMENTS,
)
from app.forge.service.snapshot_store import GovernedSnapshotStore

__all__ = [
    "AppComposition",
    "build_app_composition",
    "DEFAULT_CORPUS_MODE",
]

#: The corpus the connected application uses.  Canonical local research is the
#: default because the synthetic demonstration corpus must not answer product
#: questions when real artifacts are present.  An operator can still select
#: ``SYNTHETIC_DEMO`` explicitly.
DEFAULT_CORPUS_MODE = CorpusMode.CANONICAL_LOCAL_RESEARCH


def _default_repo_root() -> Path:
    """Repository root = the directory that contains ``corpus/``."""

    return Path(__file__).resolve().parents[3]


@dataclass
class AppComposition:
    """One composition shared by every mounted FORGE surface."""

    corpus: CorpusComposition
    ask: AskBundle
    feed: MarketDataFeed
    snapshots: GovernedSnapshotStore
    snapshot_provider: MaterializedSnapshotProvider
    feed_mode: FeedMode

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
            "corpus": self.corpus.status_payload(),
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
            "authority": {
                "authentication": "shared",
                "persistence": type(self.store).__name__,
                "surfaces": ["ask", "markets", "models", "research"],
            },
        }


def build_app_composition(
    *,
    corpus_mode: CorpusMode | str = DEFAULT_CORPUS_MODE,
    repo_root: Path | str | None = None,
    feed_mode: FeedMode = FeedMode.OFFLINE_REPLAY,
    instruments: tuple[str, ...] = OFFLINE_REPLAY_INSTRUMENTS,
    registry: InstrumentRegistry | None = None,
    clock: Any = None,
) -> AppComposition:
    """Build the whole connected application over one authority."""

    corpus = build_corpus(corpus_mode, repo_root=repo_root or _default_repo_root())
    snapshots = GovernedSnapshotStore()
    snapshot_provider = MaterializedSnapshotProvider(store=snapshots)

    ask = build_bundle(
        corpus=corpus,
        snapshot_provider=snapshot_provider,
        provision_dev_operator=(config.ENVIRONMENT == "dev"),
    )

    feed = build_market_feed(
        registry=registry,
        clock=clock,
        mode=feed_mode,
        instruments=instruments,
        snapshots=snapshots,
    )

    return AppComposition(
        corpus=corpus,
        ask=ask,
        feed=feed,
        snapshots=snapshots,
        snapshot_provider=snapshot_provider,
        feed_mode=feed_mode,
    )
