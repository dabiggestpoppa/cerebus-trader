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

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Mapping

from app.forge.backfill import mappings as _legacy_mappings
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
    SetupRecord,
    digest_text,
    load_canonical_research,
)
from app.forge.research.statistic_registry import (
    StatisticRegistry,
    build_statistic_registry,
)
from app.forge.retrieval import IndexBuildMode, RetrievalIndex
from app.forge.retrieval import build_index as build_retrieval_index
from app.forge.ask_cerebus.retrieval.semantic import (
    EmptySemanticIndex,
    SemanticCandidate,
)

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
    semantic: Any = None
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
            "setup_count": len(getattr(self.research, "setups", ()) or ()),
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


def _model_object(
    model: ModelRecord, claims: tuple[ClaimRecord, ...] = ()
) -> CanonicalObjectRecord:
    try:
        canonical_id = _legacy_mappings.resolve_canonical_id(
            model.model_id, ObjectType.MODEL
        )
    except ValueError:
        canonical_id = model.model_id
    # Claim registry rows that name this model are source-backed links, so a
    # model question can reach its claims and evidence through the same Book I
    # navigation chain (model -> claim -> evidence).
    claim_references = tuple(
        CanonicalReference(target_id=claim.claim_id, relation="supports_model")
        for claim in claims
        if claim.model_id == model.model_id
    )
    return CanonicalObjectRecord(
        canonical_id=canonical_id,
        object_type=ObjectType.MODEL,
        title=model.title,
        version=model.model_version or "UNVERSIONED",
        status=EvidenceStatus.OBSERVED,
        exposure=ProductExposure.SUBSCRIBER_MODEL,
        layer=CANONICAL_LAYER_MAP.get(model.layer or "", CanonicalLayer.NONE),
        references=claim_references,
        metadata={"card": model.to_dict()},
    )


def _setup_object(setup: SetupRecord) -> CanonicalObjectRecord:
    """One setup/operator card as a governed SETUP object.

    Identity (``SET.``), status projection and evidence links come from the
    record, which resolves them through the frozen legacy registry.  A card
    that failed validation keeps its verbatim spelling in metadata; the
    governed fallbacks below only fire for such cards and are never reached
    by the current corpus.
    """
    references: list[CanonicalReference] = [
        CanonicalReference(target_id=parent, relation="parent")
        for parent in setup.parent_model_ids
    ]
    references.extend(
        CanonicalReference(target_id=evidence, relation="supported_by")
        for evidence in setup.evidence_ids
    )
    return CanonicalObjectRecord(
        canonical_id=setup.canonical_id,
        object_type=ObjectType.SETUP,
        title=setup.title,
        version=setup.version,
        status=setup.status or EvidenceStatus.CANDIDATE,
        exposure=setup.product_exposure or ProductExposure.RESEARCH_LAB,
        layer=CanonicalLayer.NONE,
        references=tuple(references),
        metadata={
            "card": setup.to_dict(),
            "source_path": setup.source_path,
            "content_digest": setup.content_digest,
        },
    )


def _setup_artifact(setup: SetupRecord) -> ArtifactRecord:
    return ArtifactRecord(
        artifact_id="ART." + setup.content_digest.split(":", 1)[1][:24].upper(),
        source_class="MARKDOWN",
        title=setup.title,
        source_generation="",
        locator=setup.source_path,
        content_identity=setup.content_digest,
        source_state="READ",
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

    supplemental_claims, supplemental_evidence, overridden = (
        _load_supplemental_research(root, bundle)
    )
    evidence_records = tuple(bundle.evidence) + supplemental_evidence
    claim_records = tuple(
        claim for claim in bundle.claims if claim.claim_id not in overridden
    ) + supplemental_claims

    gateway = InMemoryPersistenceGateway()
    artifacts: dict[str, ArtifactRecord] = {}
    with gateway.transaction():
        for record in evidence_records:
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
        for claim in claim_records:
            gateway.create_object(_claim_object(claim))
        for model in bundle.models:
            gateway.create_object(_model_object(model, claim_records))
        for setup in bundle.setups:
            artifact = _setup_artifact(setup)
            if artifact.artifact_id not in artifacts:
                gateway.create_artifact(artifact)
                artifacts[artifact.artifact_id] = artifact
            gateway.create_object(_setup_object(setup))
            gateway.add_provenance_edge(
                ProvenanceEdgeRecord(
                    artifact.artifact_id, setup.canonical_id, "SUPPORTS"
                )
            )

    index = RetrievalIndex()
    build_retrieval_index(gateway, index=index, mode=IndexBuildMode.APPLY)

    statistics = build_statistic_registry(evidence_records)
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
        semantic=_load_research_passages(root),
        notes=tuple(bundle.notes),
    )


#: Source-backed XAU research records compiled from the frozen model document.
#: They extend the Ask CEREBUS corpus with the Gold research content the
#: frozen cards state, without changing the frozen Book I canonical snapshot.
SUPPLEMENTAL_RESEARCH_PATH = "corpus/canonical/research/XAU_RESEARCH_RECORDS_V1.json"
_SUPPLEMENT_STATUS = {
    "VALIDATED": EvidenceStatus.VALIDATED,
    "VALIDATED_SMALL_N": EvidenceStatus.VALIDATED,
    "RESEARCH_FLAG": EvidenceStatus.RESEARCH_FLAG,
    "RESEARCH_FLAG_SMALL_N": EvidenceStatus.RESEARCH_FLAG,
    "CANDIDATE": EvidenceStatus.CANDIDATE,
    "PARKED": EvidenceStatus.PARKED,
}


def _load_supplemental_research(
    root: Path, bundle: CanonicalResearchBundle
) -> tuple[tuple[ClaimRecord, ...], tuple[EvidenceRecord, ...], frozenset[str]]:
    """Load the curated XAU research supplement, if present and readable."""

    path = root / SUPPLEMENTAL_RESEARCH_PATH
    if not path.is_file():
        return (), (), frozenset()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return (), (), frozenset()
    if not isinstance(payload, dict):
        return (), (), frozenset()
    source_document = str(payload.get("source_document") or "")
    source_file = root / source_document
    if not source_document or not source_file.is_file():
        return (), (), frozenset()
    try:
        source_digest = digest_text(source_file.read_text(encoding="utf-8"))
    except OSError:
        return (), (), frozenset()

    claims: list[ClaimRecord] = []
    overridden: set[str] = set()
    for entry in payload.get("claims") or ():
        if not isinstance(entry, dict):
            continue
        claim_id = str(entry.get("claim_id") or "").strip()
        if not claim_id:
            continue
        if entry.get("override"):
            overridden.add(claim_id)
        claims.append(
            ClaimRecord(
                claim_id=claim_id,
                model_id=str(entry.get("model_id") or ""),
                claim_text=str(entry.get("claim_text") or ""),
                evidence_id=str(entry.get("evidence_id") or ""),
                reported_status=str(entry.get("reported_status") or ""),
                layer=str(entry.get("layer") or ""),
                source_path=SUPPLEMENTAL_RESEARCH_PATH,
            )
        )

    existing_evidence = {record.evidence_id for record in bundle.evidence}
    evidence: list[EvidenceRecord] = []
    for entry in payload.get("evidence") or ():
        if not isinstance(entry, dict):
            continue
        evidence_id = str(entry.get("evidence_id") or "").strip()
        if not evidence_id or evidence_id in existing_evidence:
            continue
        status = str(entry.get("status") or "").upper()
        evidence.append(
            EvidenceRecord(
                evidence_id=evidence_id,
                title=str(entry.get("title") or ""),
                claim_id=str(entry.get("claim_id") or "") or None,
                source_path=source_document,
                content_digest=source_digest,
                research_generation=str(entry.get("source_generation") or "") or None,
                instrument=str(entry.get("market") or "") or None,
                evidence_type=str(entry.get("evidence_type") or "") or None,
                reported_status=status or None,
                lifecycle=_SUPPLEMENT_STATUS.get(status),
                sample_size=entry.get("sample_n"),
                sample_size_label=entry.get("sample_n_label"),
                numerator=entry.get("numerator"),
                denominator=entry.get("denominator"),
                reported_rate=entry.get("reported_rate"),
                measure=entry.get("measure"),
                units=entry.get("units"),
                study_period=entry.get("study_period"),
                data_cutoff=entry.get("data_cutoff"),
                population=entry.get("population"),
                conditioning_event=entry.get("conditioning_event"),
                oos_status=str(entry.get("oos_status") or "UNAVAILABLE"),
                limitations=tuple(entry.get("limitations") or ()),
                exact_claim=entry.get("exact_claim"),
                provenance=f"{source_document}#{source_digest.split(':', 1)[1][:19]}",
                population_basis="HEADER",
                conditioning_basis="HEADER",
            )
        )
    return tuple(claims), tuple(evidence), frozenset(overridden)


#: Curated source-backed research passages for Ask CEREBUS. A passage is
#: admitted only when its text is a verbatim excerpt of the cited source file.
RESEARCH_PASSAGES_PATH = "corpus/canonical/research/XAU_RESEARCH_PASSAGES_V1.json"
_PASSAGE_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "condition",
        "conditions",
        "do",
        "does",
        "entry",
        "explain",
        "for",
        "how",
        "in",
        "is",
        "model",
        "of",
        "on",
        "or",
        "the",
        "to",
        "was",
        "were",
        "what",
        "why",
        "with",
    }
)
_MODEL_TOPIC_TOKENS = frozenset({"gold", "game", "architecture"})
_PASSAGE_TOKEN = re.compile(r"[a-z]+|\d+(?:\.\d+)?%?")


def _passage_tokens(text: str) -> frozenset[str]:
    return frozenset(_PASSAGE_TOKEN.findall((text or "").lower()))


@dataclass(frozen=True)
class ResearchPassage:
    passage_id: str
    object_id: str
    text: str
    quote_scope: str
    source_path: str
    keywords: tuple[str, ...] = ()


class LocalResearchSemanticIndex:
    """Deterministic local passage search over authorized canonical ids."""

    def __init__(self, passages: tuple[ResearchPassage, ...]) -> None:
        self.passages = tuple(passages)

    def search(
        self, query: str, authorized_ids: frozenset[str], limit: int
    ) -> tuple[SemanticCandidate, ...]:
        tokens = _passage_tokens(query) - _PASSAGE_STOPWORDS
        ranked: list[tuple[float, ResearchPassage]] = []
        for passage in self.passages:
            if passage.object_id not in authorized_ids:
                continue
            keyword_tokens = _passage_tokens(" ".join(passage.keywords))
            searchable = _passage_tokens(passage.text) | keyword_tokens
            overlap = len(tokens & searchable)
            is_model = passage.object_id.startswith("MOD.")
            if overlap == 0 and not (is_model and (tokens & _MODEL_TOPIC_TOKENS)):
                continue
            keyword_hits = len(tokens & keyword_tokens)
            score = float(overlap * 10 + (1 if is_model else 0) + keyword_hits * 6)
            ranked.append((score, passage))
        ranked.sort(key=lambda item: (-item[0], item[1].passage_id))
        return tuple(
            SemanticCandidate(
                object_id=passage.object_id,
                text=passage.text,
                score=score,
                quote_scope=passage.quote_scope,
            )
            for score, passage in ranked[: min(limit, 2)]
        )


def _load_research_passages(root: Path) -> Any:
    path = root / RESEARCH_PASSAGES_PATH
    if not path.is_file():
        return EmptySemanticIndex()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return EmptySemanticIndex()
    entries = payload.get("passages") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return EmptySemanticIndex()
    admitted: list[ResearchPassage] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        passage_id = str(entry.get("passage_id") or "").strip()
        object_id = str(entry.get("object_id") or "").strip()
        text = " ".join(str(entry.get("text") or "").split())
        source_path = str(entry.get("source_path") or "").strip()
        quote_scope = str(entry.get("quote_scope") or "BOUNDED").strip()
        raw_keywords = entry.get("keywords") or ()
        keywords = (
            tuple(str(value).strip() for value in raw_keywords if str(value).strip())
            if isinstance(raw_keywords, list)
            else ()
        )
        if not passage_id or not object_id or not text or not source_path:
            continue
        if quote_scope in {"", "NONE"}:
            continue
        relative = Path(source_path)
        if relative.is_absolute() or ".." in relative.parts:
            continue
        source = root / relative
        if not source.is_file():
            continue
        try:
            source_text = " ".join(source.read_text(encoding="utf-8").split())
        except OSError:
            continue
        if text not in source_text:
            continue
        admitted.append(
            ResearchPassage(
                passage_id=passage_id,
                object_id=object_id,
                text=text,
                quote_scope=quote_scope,
                source_path=source_path,
                keywords=keywords,
            )
        )
    if not admitted:
        return EmptySemanticIndex()
    return LocalResearchSemanticIndex(tuple(admitted))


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
