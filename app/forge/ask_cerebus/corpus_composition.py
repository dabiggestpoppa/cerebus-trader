"""Explicit corpus composition for the connected application (BA-54 §5).

The connected application previously had exactly one corpus: the synthetic
demonstration index built by ``offline_corpus.build_demo_index()``.  This
module makes corpus selection an explicit, named choice and removes the
possibility of a silent downgrade:

* ``SYNTHETIC_DEMO`` — the BA-51 demonstration fixtures.  Labelled synthetic;
  never evidence, never a canonical answer.
* ``CANONICAL_LOCAL_RESEARCH`` — the real ``corpus/canonical`` artifacts that
  are present in this repository, compiled into a published retrieval
  generation through the *same* Book I index builder.
* ``AUTHORIZED_HISTORICAL_REPLAY`` / ``AUTHORIZED_LIVE`` — declared modes that
  refuse until an operator composition supplies authorized market data.

``build_corpus`` never falls back.  If the canonical corpus is absent or
unreadable, the composition reports ``UNAVAILABLE`` with the named missing
source and serves no answers, rather than quietly answering from synthetic
fixtures.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Mapping

from app.forge.canonical import (
    CanonicalReference,
    EvidenceStatus,
    Layer as CanonicalLayer,
    ObjectType,
    ProductExposure,
)
from app.forge.persistence.memory import InMemoryPersistenceGateway
from app.forge.persistence.records import (
    ArtifactRecord,
    CanonicalObjectRecord,
    ProvenanceEdgeRecord,
)
from app.forge.research.canonical_research import (
    CanonicalResearchBundle,
    ClaimRecord,
    EvidenceRecord,
    ModelRecord,
    load_canonical_research,
)
from app.forge.research.statistic_registry import (
    StatisticRegistry,
    build_statistic_registry,
)
from app.forge.retrieval import IndexBuildMode, RetrievalIndex
from app.forge.retrieval import build_index as build_retrieval_index

__all__ = [
    "CorpusMode",
    "CorpusComposition",
    "CANONICAL_LAYER_MAP",
    "build_corpus",
    "compose_canonical_corpus",
]

#: Card layer spellings -> Book I layer vocabulary.  An unmapped spelling is
#: ``NONE`` (unresolved), never guessed into a layer.
CANONICAL_LAYER_MAP: Mapping[str, CanonicalLayer] = {
    "L1": CanonicalLayer.L1,
    "L2": CanonicalLayer.L2,
    "L3": CanonicalLayer.L3,
    "CROSS_LAYER": CanonicalLayer.CROSS_LAYER,
}

#: Exposure of canonical research served through this application.  Research
#: cards are research-lab material; model cards are subscriber-model material.
_EVIDENCE_EXPOSURE = ProductExposure.RESEARCH_LAB


class CorpusMode(str, Enum):
    """The four declared corpus modes (BA-54 §5)."""

    SYNTHETIC_DEMO = "SYNTHETIC_DEMO"
    CANONICAL_LOCAL_RESEARCH = "CANONICAL_LOCAL_RESEARCH"
    AUTHORIZED_HISTORICAL_REPLAY = "AUTHORIZED_HISTORICAL_REPLAY"
    AUTHORIZED_LIVE = "AUTHORIZED_LIVE"


@dataclass
class CorpusComposition:
    """One composed corpus: index, backing store and its honest status."""

    mode: CorpusMode
    index: RetrievalIndex
    store: InMemoryPersistenceGateway
    label: str
    status: str  # READY | UNAVAILABLE
    generation: int
    is_synthetic: bool
    unavailable_reason: str | None = None
    research: CanonicalResearchBundle | None = None
    statistics: StatisticRegistry | None = None
    statistics_by_evidence: dict[str, dict] = field(default_factory=dict)
    notes: tuple[str, ...] = ()

    def evidence_for(self, evidence_id: str) -> EvidenceRecord | None:
        if self.research is None:
            return None
        return self.research.evidence_by_id(evidence_id)

    def status_payload(self) -> dict:
        return {
            "mode": self.mode.value,
            "status": self.status,
            "label": self.label,
            "generation": self.generation,
            "is_synthetic": self.is_synthetic,
            "unavailable_reason": self.unavailable_reason,
            "evidence_count": len(self.research.evidence) if self.research else 0,
            "claim_count": len(self.research.claims) if self.research else 0,
            "model_count": len(self.research.models) if self.research else 0,
            "missing_sources": list(self.research.missing_sources)
            if self.research
            else [],
            "statistics": self.statistics.status() if self.statistics else None,
            "notes": list(self.notes),
        }


def _digest_artifact(record: EvidenceRecord) -> ArtifactRecord:
    return ArtifactRecord(
        artifact_id="ART." + record.content_digest.split(":", 1)[1][:24].upper(),
        source_class="MARKDOWN",
        title=record.title,
        source_generation=record.research_generation or "",
        locator=record.source_path,
        content_identity=record.content_digest,
        source_state="READ",
    )


def _evidence_object(record: EvidenceRecord) -> CanonicalObjectRecord:
    references: list[CanonicalReference] = []
    if record.claim_id:
        references.append(
            CanonicalReference(target_id=record.claim_id, relation="supports_claim")
        )
    return CanonicalObjectRecord(
        canonical_id=record.evidence_id,
        object_type=ObjectType.EVIDENCE,
        title=record.title,
        version="V1",
        status=record.lifecycle or EvidenceStatus.CANDIDATE,
        exposure=_EVIDENCE_EXPOSURE,
        layer=CanonicalLayer.NONE,
        references=tuple(references),
        metadata={
            "card": record.to_dict(),
            "source_path": record.source_path,
            "content_digest": record.content_digest,
        },
    )


def _claim_object(claim: ClaimRecord) -> CanonicalObjectRecord:
    return CanonicalObjectRecord(
        canonical_id=claim.claim_id,
        object_type=ObjectType.CLAIM,
        title=claim.claim_text,
        version="V1",
        status=EvidenceStatus.CANDIDATE,
        exposure=_EVIDENCE_EXPOSURE,
        layer=CANONICAL_LAYER_MAP.get(claim.layer, CanonicalLayer.NONE),
        references=(
            CanonicalReference(target_id=claim.evidence_id, relation="supported_by"),
        ),
        metadata={"claim": claim.to_dict()},
    )


def _model_object(model: ModelRecord) -> CanonicalObjectRecord:
    return CanonicalObjectRecord(
        canonical_id=model.model_id,
        object_type=ObjectType.MODEL,
        title=model.title,
        version=model.model_version or "UNVERSIONED",
        status=EvidenceStatus.OBSERVED,
        exposure=ProductExposure.SUBSCRIBER_MODEL,
        layer=CANONICAL_LAYER_MAP.get(model.layer or "", CanonicalLayer.NONE),
        references=(),
        metadata={"card": model.to_dict()},
    )


def compose_canonical_corpus(
    repo_root: Path | str | None = None,
) -> CorpusComposition:
    """Compile the present canonical artifacts into a retrieval generation.

    Missing or unreadable sources produce ``UNAVAILABLE``.  Synthetic content is
    never substituted.
    """

    root = Path(repo_root) if repo_root is not None else Path.cwd()
    try:
        bundle = load_canonical_research(root)
    except OSError as exc:  # unreadable corpus is an honest unavailability
        return CorpusComposition(
            mode=CorpusMode.CANONICAL_LOCAL_RESEARCH,
            index=RetrievalIndex(),
            store=InMemoryPersistenceGateway(),
            label="canonical-local-research",
            status="UNAVAILABLE",
            generation=0,
            is_synthetic=False,
            unavailable_reason=f"canonical corpus unreadable: {type(exc).__name__}",
            notes=("no synthetic fallback is performed",),
        )

    if not bundle.evidence and not bundle.models and not bundle.claims:
        return CorpusComposition(
            mode=CorpusMode.CANONICAL_LOCAL_RESEARCH,
            index=RetrievalIndex(),
            store=InMemoryPersistenceGateway(),
            label="canonical-local-research",
            status="UNAVAILABLE",
            generation=0,
            is_synthetic=False,
            unavailable_reason="canonical corpus contains no readable records",
            research=bundle,
            notes=tuple(bundle.notes) + ("no synthetic fallback is performed",),
        )

    gateway = InMemoryPersistenceGateway()
    artifacts: dict[str, ArtifactRecord] = {}
    with gateway.transaction():
        for record in bundle.evidence:
            artifact = _digest_artifact(record)
            if artifact.artifact_id not in artifacts:
                gateway.create_artifact(artifact)
                artifacts[artifact.artifact_id] = artifact
            gateway.create_object(_evidence_object(record))
            gateway.add_provenance_edge(
                ProvenanceEdgeRecord(
                    artifact.artifact_id, record.evidence_id, "SUPPORTS"
                )
            )
        for claim in bundle.claims:
            gateway.create_object(_claim_object(claim))
        for model in bundle.models:
            gateway.create_object(_model_object(model))

    index = RetrievalIndex()
    build_retrieval_index(gateway, index=index, mode=IndexBuildMode.APPLY)

    statistics = build_statistic_registry(bundle.evidence)
    return CorpusComposition(
        mode=CorpusMode.CANONICAL_LOCAL_RESEARCH,
        index=index,
        store=gateway,
        label="canonical-local-research",
        status="READY",
        generation=index.generation_number,
        is_synthetic=False,
        research=bundle,
        statistics=statistics,
        statistics_by_evidence=statistics.as_dict(),
        notes=tuple(bundle.notes),
    )


def _compose_synthetic() -> CorpusComposition:
    from app.forge.ask_cerebus.offline_corpus import EVIDENCE_STATISTICS, build_demo_index

    index, store = build_demo_index()
    return CorpusComposition(
        mode=CorpusMode.SYNTHETIC_DEMO,
        index=index,
        store=store,
        label="synthetic-demonstration",
        status="READY",
        generation=index.generation_number,
        is_synthetic=True,
        statistics_by_evidence=dict(EVIDENCE_STATISTICS),
        notes=(
            "synthetic demonstration fixtures: never evidence, never canonical",
        ),
    )


def build_corpus(
    mode: CorpusMode | str = CorpusMode.CANONICAL_LOCAL_RESEARCH,
    *,
    repo_root: Path | str | None = None,
) -> CorpusComposition:
    """Compose exactly the requested mode.  No fallback, ever."""

    resolved = CorpusMode(mode) if not isinstance(mode, CorpusMode) else mode
    if resolved is CorpusMode.SYNTHETIC_DEMO:
        return _compose_synthetic()
    if resolved is CorpusMode.CANONICAL_LOCAL_RESEARCH:
        return compose_canonical_corpus(repo_root)
    # Authorized market-data modes need an operator-supplied authorized source.
    return CorpusComposition(
        mode=resolved,
        index=RetrievalIndex(),
        store=InMemoryPersistenceGateway(),
        label=resolved.value.lower(),
        status="UNAVAILABLE",
        generation=0,
        is_synthetic=False,
        unavailable_reason=(
            "this mode requires an operator-authorized data source; "
            "none was supplied to the composition"
        ),
        notes=("no synthetic fallback is performed",),
    )
