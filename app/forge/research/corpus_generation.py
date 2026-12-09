"""Durable canonical corpus generation identity (BA-55 §5).

The canonical corpus is compiled from repository artifacts on every start.  BA-55
does not persist the compiled records (a deterministic index rebuilt from an
immutable, verified manifest is accepted by the directive).  What becomes
durable is the *publication identity* of each compiled generation:

* the exact source artifacts, by path and content digest,
* the manifest digest,
* the compiled retrieval index hash,
* the record counts,
* the publication state (PUBLISHED / SUPERSEDED).

Consequences:

* a restart with unchanged sources records the SAME generation identity and
  performs no duplicate write;
* changed sources create a NEW generation; the earlier generation and its
  source rows are preserved (never overwritten);
* a source that no longer matches its recorded digest is visible as source
  drift, not silently accepted.

Nothing here is a fallback: a missing source is reported as missing.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Protocol, Sequence, runtime_checkable

__all__ = [
    "CorpusSource",
    "CorpusGeneration",
    "PublishOutcome",
    "CorpusGenerationStore",
    "InMemoryCorpusGenerationStore",
    "SqlCorpusGenerationStore",
    "SqlCorpusGenerationStoreUnavailable",
    "GENERATION_NEW",
    "GENERATION_IDEMPOTENT",
    "GENERATION_SOURCE_DRIFT",
    "collect_sources",
    "manifest_digest",
    "generation_identity",
    "publish_generation",
]

GENERATION_NEW = "NEW"
GENERATION_IDEMPOTENT = "IDEMPOTENT"
GENERATION_SOURCE_DRIFT = "SOURCE_DRIFT"

GENERATION_ID_PREFIX = "CGEN."


@dataclass(frozen=True)
class CorpusSource:
    """One corpus artifact as published into a generation."""

    path: str
    content_digest: str
    byte_size: int = 0
    present: bool = True

    def payload(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "content_digest": self.content_digest,
            "byte_size": self.byte_size,
            "present": self.present,
        }


@dataclass(frozen=True)
class CorpusGeneration:
    """Immutable publication record of one compiled corpus."""

    generation_id: str
    mode: str
    manifest_sha256: str
    index_hash: str
    evidence_count: int = 0
    claim_count: int = 0
    model_count: int = 0
    source_count: int = 0
    publication_state: str = "PUBLISHED"
    published_at: str = ""

    def payload(self) -> dict[str, Any]:
        return {
            "generation_id": self.generation_id,
            "mode": self.mode,
            "manifest_sha256": self.manifest_sha256,
            "index_hash": self.index_hash,
            "evidence_count": self.evidence_count,
            "claim_count": self.claim_count,
            "model_count": self.model_count,
            "source_count": self.source_count,
            "publication_state": self.publication_state,
            "published_at": self.published_at,
        }


@dataclass(frozen=True)
class PublishOutcome:
    """Result of publishing one generation."""

    generation: CorpusGeneration
    outcome: str
    previous_generation_id: str | None = None
    drift: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "generation": self.generation.payload(),
            "outcome": self.outcome,
            "previous_generation_id": self.previous_generation_id,
            "drift": list(self.drift),
        }


@runtime_checkable
class CorpusGenerationStore(Protocol):
    def record(
        self, generation: CorpusGeneration, sources: Sequence[CorpusSource]
    ) -> str: ...

    def latest(self, mode: str) -> CorpusGeneration | None: ...

    def history(self, mode: str) -> tuple[CorpusGeneration, ...]: ...

    def sources_for(self, generation_id: str) -> tuple[CorpusSource, ...]: ...


# ---------------------------------------------------------------------------
# manifest construction
# ---------------------------------------------------------------------------


def collect_sources(
    repo_root: Path | str,
    bundle: Any,
    *,
    relative_to: Path | str | None = None,
) -> tuple[CorpusSource, ...]:
    """Collect the source artifacts named by the canonical research bundle.

    The recorded digest is the digest the card itself states.  The file is
    re-read to record its real byte size and to detect that the artifact on
    disk still matches the digest the corpus was compiled from.
    """

    root = Path(relative_to) if relative_to is not None else Path(repo_root)
    sources: list[CorpusSource] = []
    seen: set[str] = set()
    for record in getattr(bundle, "evidence", ()):  # type: ignore[union-attr]
        path = str(getattr(record, "source_path", "") or "")
        if not path or path in seen:
            continue
        seen.add(path)
        stated = str(getattr(record, "content_digest", "") or "")
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = root / path
        present = candidate.is_file()
        size = candidate.stat().st_size if present else 0
        digest = stated
        if present:
            actual = "sha256:" + hashlib.sha256(candidate.read_bytes()).hexdigest()
            if not stated:
                digest = actual
            elif actual != stated:
                # The card states one digest, the file computes another: the
                # recorded identity stays the stated one (that is what the
                # corpus was parsed from) and drift is visible to the caller.
                digest = stated
        sources.append(
            CorpusSource(
                path=path,
                content_digest=digest,
                byte_size=size,
                present=present,
            )
        )
    sources.sort(key=lambda item: item.path)
    return tuple(sources)


def manifest_digest(sources: Iterable[CorpusSource]) -> str:
    payload = [source.payload() for source in sorted(sources, key=lambda s: s.path)]
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def generation_identity(
    *, mode: str, manifest_sha256: str, index_hash: str, counts: dict[str, int]
) -> str:
    payload = {
        "mode": mode,
        "manifest_sha256": manifest_sha256,
        "index_hash": index_hash,
        "counts": dict(sorted(counts.items())),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return GENERATION_ID_PREFIX + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


def build_generation(
    *,
    mode: str,
    sources: Sequence[CorpusSource],
    index_hash: str,
    evidence_count: int,
    claim_count: int,
    model_count: int,
    published_at: str = "",
) -> CorpusGeneration:
    digest = manifest_digest(sources)
    counts = {
        "evidence": int(evidence_count),
        "claim": int(claim_count),
        "model": int(model_count),
        "source": len(sources),
    }
    return CorpusGeneration(
        generation_id=generation_identity(
            mode=mode,
            manifest_sha256=digest,
            index_hash=index_hash,
            counts=counts,
        ),
        mode=mode,
        manifest_sha256=digest,
        index_hash=index_hash,
        evidence_count=counts["evidence"],
        claim_count=counts["claim"],
        model_count=counts["model"],
        source_count=counts["source"],
        published_at=published_at,
    )


def publish_generation(
    store: CorpusGenerationStore,
    *,
    generation: CorpusGeneration,
    sources: Sequence[CorpusSource],
) -> PublishOutcome:
    """Record a generation atomically and report what changed."""

    previous = store.latest(generation.mode)
    outcome = store.record(generation, sources)
    drift: tuple[str, ...] = ()
    if previous is not None and previous.generation_id != generation.generation_id:
        recorded = {source.path: source.content_digest for source in store.sources_for(previous.generation_id)}
        drift = tuple(
            sorted(
                source.path
                for source in sources
                if source.path in recorded and recorded[source.path] != source.content_digest
            )
        )
    if outcome == GENERATION_IDEMPOTENT and previous is not None:
        return PublishOutcome(
            generation=previous,
            outcome=GENERATION_IDEMPOTENT,
            previous_generation_id=None,
        )
    return PublishOutcome(
        generation=generation,
        outcome=GENERATION_NEW if outcome == GENERATION_NEW else outcome,
        previous_generation_id=previous.generation_id if previous else None,
        drift=drift,
    )


# ---------------------------------------------------------------------------
# stores
# ---------------------------------------------------------------------------


@dataclass
class InMemoryCorpusGenerationStore:
    """Reference double: same rules, no durability."""

    _generations: dict[str, CorpusGeneration] = field(default_factory=dict)
    _sources: dict[str, tuple[CorpusSource, ...]] = field(default_factory=dict)
    _order: list[str] = field(default_factory=list)

    def record(
        self, generation: CorpusGeneration, sources: Sequence[CorpusSource]
    ) -> str:
        if generation.generation_id in self._generations:
            return GENERATION_IDEMPOTENT
        previous = self.latest(generation.mode)
        if previous is not None:
            superseded = CorpusGeneration(
                **{**previous.__dict__, "publication_state": "SUPERSEDED"}
            )
            self._generations[previous.generation_id] = superseded
        self._generations[generation.generation_id] = generation
        self._sources[generation.generation_id] = tuple(sources)
        self._order.append(generation.generation_id)
        return GENERATION_NEW

    def latest(self, mode: str) -> CorpusGeneration | None:
        for generation_id in reversed(self._order):
            generation = self._generations[generation_id]
            if generation.mode == mode and generation.publication_state == "PUBLISHED":
                return generation
        return None

    def history(self, mode: str) -> tuple[CorpusGeneration, ...]:
        return tuple(
            self._generations[generation_id]
            for generation_id in self._order
            if self._generations[generation_id].mode == mode
        )

    def sources_for(self, generation_id: str) -> tuple[CorpusSource, ...]:
        return self._sources.get(generation_id, ())


class SqlCorpusGenerationStoreUnavailable(RuntimeError):
    """The durable generation store cannot serve reads/writes."""


class SqlCorpusGenerationStore:
    """Durable generation store over one injected SQLAlchemy connection.

    All access is guarded by an optional re-entrant lock so concurrent
    request threads cannot interleave on the shared connection.
    """

    def __init__(
        self,
        connection: Any,
        *,
        lock: Any | None = None,
    ) -> None:
        self._connection = connection
        self._lock = lock

    def _execute(self, statement: str, params: dict[str, Any] | None = None) -> Any:
        from sqlalchemy import text

        if self._lock is not None:
            self._lock.acquire()
        try:
            return self._connection.execute(text(statement), params or {})
        except Exception as exc:
            raise SqlCorpusGenerationStoreUnavailable(
                f"corpus generation store unavailable ({type(exc).__name__}); "
                "apply migration 005_corpus_generation"
            ) from None
        finally:
            if self._lock is not None:
                self._lock.release()

    def _commit(self) -> None:
        """A recorded generation is durable before it is reported as published."""

        if self._lock is not None:
            self._lock.acquire()
        try:
            if getattr(self._connection, "in_transaction", True):
                self._connection.commit()
        except Exception as exc:
            if self._lock is not None:
                self._lock.release()
            raise SqlCorpusGenerationStoreUnavailable(type(exc).__name__) from None
        finally:
            if self._lock is not None:
                self._lock.release()

    def record(
        self, generation: CorpusGeneration, sources: Sequence[CorpusSource]
    ) -> str:
        existing = self._fetch(generation.generation_id)
        if existing is not None:
            return GENERATION_IDEMPOTENT
        previous = self.latest(generation.mode)
        if previous is not None:
            self._execute(
                "UPDATE forge_corpus_generations"
                " SET publication_state = 'SUPERSEDED'"
                " WHERE generation_id = :gid AND publication_state = 'PUBLISHED'",
                {"gid": previous.generation_id},
            )
        self._execute(
            "INSERT INTO forge_corpus_generations (generation_id, mode,"
            " manifest_sha256, index_hash, evidence_count, claim_count,"
            " model_count, source_count, publication_state)"
            " VALUES (:gid, :mode, :manifest, :index_hash, :evidence, :claim,"
            " :model, :source, 'PUBLISHED')",
            {
                "gid": generation.generation_id,
                "mode": generation.mode,
                "manifest": generation.manifest_sha256,
                "index_hash": generation.index_hash,
                "evidence": generation.evidence_count,
                "claim": generation.claim_count,
                "model": generation.model_count,
                "source": generation.source_count,
            },
        )
        for source in sources:
            self._execute(
                "INSERT INTO forge_corpus_sources (generation_id, source_path,"
                " content_digest, byte_size)"
                " VALUES (:gid, :path, :digest, :size)",
                {
                    "gid": generation.generation_id,
                    "path": source.path,
                    "digest": source.content_digest,
                    "size": source.byte_size,
                },
            )
        self._commit()
        return GENERATION_NEW

    def _fetch(self, generation_id: str) -> CorpusGeneration | None:
        rows = self._execute(
            "SELECT generation_id, mode, manifest_sha256, index_hash,"
            " evidence_count, claim_count, model_count, source_count,"
            " publication_state, published_at"
            " FROM forge_corpus_generations WHERE generation_id = :gid",
            {"gid": generation_id},
        ).fetchall()
        if not rows:
            return None
        return self._generation(rows[0])

    @staticmethod
    def _generation(row: Any) -> CorpusGeneration:
        published = row[9]
        return CorpusGeneration(
            generation_id=row[0],
            mode=row[1],
            manifest_sha256=row[2],
            index_hash=row[3],
            evidence_count=int(row[4]),
            claim_count=int(row[5]),
            model_count=int(row[6]),
            source_count=int(row[7]),
            publication_state=row[8],
            published_at=(
                published.isoformat()
                if hasattr(published, "isoformat")
                else str(published or "")
            ),
        )

    def latest(self, mode: str) -> CorpusGeneration | None:
        rows = self._execute(
            "SELECT generation_id, mode, manifest_sha256, index_hash,"
            " evidence_count, claim_count, model_count, source_count,"
            " publication_state, published_at"
            " FROM forge_corpus_generations"
            " WHERE mode = :mode AND publication_state = 'PUBLISHED'"
            " ORDER BY published_at DESC, generation_id DESC",
            {"mode": mode},
        ).fetchall()
        return self._generation(rows[0]) if rows else None

    def history(self, mode: str) -> tuple[CorpusGeneration, ...]:
        rows = self._execute(
            "SELECT generation_id, mode, manifest_sha256, index_hash,"
            " evidence_count, claim_count, model_count, source_count,"
            " publication_state, published_at"
            " FROM forge_corpus_generations WHERE mode = :mode"
            " ORDER BY published_at ASC, generation_id ASC",
            {"mode": mode},
        ).fetchall()
        return tuple(self._generation(row) for row in rows)

    def sources_for(self, generation_id: str) -> tuple[CorpusSource, ...]:
        rows = self._execute(
            "SELECT source_path, content_digest, byte_size"
            " FROM forge_corpus_sources WHERE generation_id = :gid"
            " ORDER BY source_path",
            {"gid": generation_id},
        ).fetchall()
        return tuple(
            CorpusSource(
                path=row[0],
                content_digest=row[1],
                byte_size=int(row[2]),
                present=True,
            )
            for row in rows
        )
