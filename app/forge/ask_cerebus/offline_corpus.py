"""Deterministic synthetic corpus for the connected Ask CEREBUS path.

This module seeds the *real* canonical persistence port and builds the *real*
retrieval index over it. It does not emulate retrieval, packaging, the gateway
or IV.5: it only supplies governed canonical objects so the connected endpoint
can be exercised locally without a database, a provider or network access.

Every object here is synthetic fixture content (the same governed shapes the
ratified IV.2 fixtures use). It is deliberately small: one supported model with
validated evidence, one falsified claim, one internal-method model and one
setup. Nothing in this corpus is proprietary CEREBUS material.
"""

from __future__ import annotations

from app.forge.canonical import (
    CanonicalReference,
    ClaimIdentity,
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
from app.forge.retrieval import IndexBuildMode, RetrievalIndex
from app.forge.retrieval import build_index as build_retrieval_index

ARTIFACT_READ = "sha256:" + "a" * 64
ARTIFACT_SECOND = "sha256:" + "b" * 64

ARTIFACT_SUPPORTED = "ART.MARKDOWN." + "A" * 24
ARTIFACT_NEGATIVE = "ART.MARKDOWN." + "C" * 24


def _ref(target: str, relation: str) -> CanonicalReference:
    return CanonicalReference(target_id=target, relation=relation)


def _identity(
    market: str = "XAUUSD", event: str = "close outside band"
) -> ClaimIdentity:
    return ClaimIdentity(
        market=market,
        event_definition=event,
        conditioning_event="retest",
        clock_origin="NY",
        horizon="D1",
        tolerance="5",
        eligibility="operator",
        implementation_semantics="v1",
    )


def _artifact(artifact_id: str, locator: str, content: str) -> ArtifactRecord:
    return ArtifactRecord(
        artifact_id=artifact_id,
        source_class="MARKDOWN",
        title=artifact_id,
        locator=locator,
        content_identity=content,
        source_state="READ",
    )


def _record(
    object_id: str,
    object_type: ObjectType,
    title: str,
    *,
    status: EvidenceStatus = EvidenceStatus.CANDIDATE,
    exposure: ProductExposure = ProductExposure.SUBSCRIBER_MODEL,
    layer: CanonicalLayer = CanonicalLayer.NONE,
    references=(),
    metadata=None,
    claim_identity=None,
) -> CanonicalObjectRecord:
    return CanonicalObjectRecord(
        canonical_id=object_id,
        object_type=object_type,
        title=title,
        version="V1",
        status=status,
        exposure=exposure,
        layer=layer,
        references=tuple(references),
        metadata=metadata or {},
        claim_identity=claim_identity,
    )


def artifacts() -> tuple[ArtifactRecord, ...]:
    return (
        _artifact(ARTIFACT_SUPPORTED, "corpus/research/xau.md", ARTIFACT_READ),
        _artifact(ARTIFACT_NEGATIVE, "corpus/research/fib.md", ARTIFACT_SECOND),
    )


def records() -> tuple[CanonicalObjectRecord, ...]:
    evidence_supported = _record(
        "EV.XAU.SUPPORTED.V1",
        ObjectType.EVIDENCE,
        "Supported XAU evidence",
        status=EvidenceStatus.VALIDATED,
        exposure=ProductExposure.RESEARCH_LAB,
        metadata={
            "card": {
                "exact_claim": "XAU promotion 68 to 80",
                "market": "XAUUSD",
                "n": 240,
                "period": "2019-2025",
            }
        },
    )
    evidence_negative = _record(
        "EV.FIB.NEGATIVE.V1",
        ObjectType.EVIDENCE,
        "Fib failed hypothesis",
        status=EvidenceStatus.FALSIFIED,
        exposure=ProductExposure.RESEARCH_LAB,
        metadata={
            "card": {"exact_claim": "Fib anchor overgeneralized", "market": "CROSSASSET"}
        },
    )
    claim_supported = _record(
        "CL.XAU.GAME.SUPPORTED.V1",
        ObjectType.CLAIM,
        "Supported claim",
        status=EvidenceStatus.VALIDATED,
        exposure=ProductExposure.RESEARCH_LAB,
        references=(_ref("EV.XAU.SUPPORTED.V1", "supported_by"),),
        metadata={"claim_text": "68 percent promotion", "result": "68%"},
        claim_identity=_identity(),
    )
    claim_tracker = _record(
        "CL.BTC.TRACKER.V1",
        ObjectType.CLAIM,
        "BTC tracker claim",
        status=EvidenceStatus.CANDIDATE,
        exposure=ProductExposure.SUBSCRIBER_MODEL,
        metadata={"claim_text": "btc tracker current"},
        claim_identity=_identity("BTCUSD", "tracker"),
    )
    claim_negative = _record(
        "CL.FIB.NEGATIVE.V1",
        ObjectType.CLAIM,
        "Fib negative claim",
        status=EvidenceStatus.FALSIFIED,
        exposure=ProductExposure.RESEARCH_LAB,
        references=(_ref("EV.FIB.NEGATIVE.V1", "supported_by"),),
        metadata={"claim_text": "fib failed"},
        claim_identity=_identity("CROSSASSET", "fib"),
    )
    model_gold = _record(
        "MOD.XAU.GAME.V1",
        ObjectType.MODEL,
        "Gold Game",
        layer=CanonicalLayer.L3,
        references=(_ref("CL.XAU.GAME.SUPPORTED.V1", "has_claim"),),
        metadata={
            "card": {
                "purpose": "Gold game model",
                "source_generation": "XAU.GAME",
            }
        },
    )
    model_tracker = _record(
        "MOD.BTC.TRACKER.V1",
        ObjectType.MODEL,
        "BTC Tracker",
        references=(_ref("CL.BTC.TRACKER.V1", "has_claim"),),
        metadata={"card": {"purpose": "BTC tracker"}},
    )
    model_fib = _record(
        "MOD.FIB.RANGE_BIRTH.V1",
        ObjectType.MODEL,
        "Fib range birth",
        status=EvidenceStatus.RESEARCH_FLAG,
        exposure=ProductExposure.RESEARCH_LAB,
        references=(_ref("CL.FIB.NEGATIVE.V1", "has_claim"),),
        metadata={"card": {"purpose": "Fib", "source_generation": "FIB.R15"}},
    )
    model_internal = _record(
        "MOD.XAU.SECRET.V1",
        ObjectType.MODEL,
        "Internal secret",
        exposure=ProductExposure.INTERNAL_METHOD,
        metadata={"card": {"purpose": "internal method text"}},
    )
    setup = _record(
        "SET.XAU.QUARTER_ZONE.V1",
        ObjectType.SETUP,
        "XAU quarter zone",
        layer=CanonicalLayer.L1,
        exposure=ProductExposure.OPERATOR_ONLY,
        metadata={"card": {"purpose": "XAU setup", "market_scope": ["XAUUSD"]}},
    )
    return (
        evidence_supported,
        evidence_negative,
        claim_supported,
        claim_tracker,
        claim_negative,
        model_gold,
        model_tracker,
        model_fib,
        model_internal,
        setup,
    )


#: Authorized evidence statistics supplied as packaging detail. They are the
#: same synthetic values the corpus evidence records carry; nothing is inferred
#: at request time.
EVIDENCE_STATISTICS: dict[str, dict[str, object]] = {
    "EV.XAU.SUPPORTED.V1": {
        "metric": "promotion_rate",
        "event_identity": "close outside band",
        "conditioning_population": "XAUUSD D1",
        "sample_size": 240,
        "research_period": "2019-2025",
        "oos_status": "UNAVAILABLE",
    }
}


def provenance_edges() -> tuple[ProvenanceEdgeRecord, ...]:
    return (
        ProvenanceEdgeRecord(ARTIFACT_SUPPORTED, "EV.XAU.SUPPORTED.V1", "SUPPORTS"),
        ProvenanceEdgeRecord(ARTIFACT_NEGATIVE, "EV.FIB.NEGATIVE.V1", "SUPPORTS"),
        ProvenanceEdgeRecord(ARTIFACT_NEGATIVE, "CL.FIB.NEGATIVE.V1", "SUPPORTS"),
    )


def seed_gateway(gateway: InMemoryPersistenceGateway) -> InMemoryPersistenceGateway:
    """Seed the canonical state into a fresh in-memory persistence gateway."""

    with gateway.transaction():
        for artifact in artifacts():
            gateway.create_artifact(artifact)
        for record in records():
            gateway.create_object(record)
        for edge in provenance_edges():
            gateway.add_provenance_edge(edge)
    return gateway


def build_demo_index(
    gateway: InMemoryPersistenceGateway | None = None,
) -> tuple[RetrievalIndex, InMemoryPersistenceGateway]:
    """Seed and compile a published retrieval generation.

    Returns the index and the gateway that backs it, because authentication
    sessions live in the same persistence port.
    """

    store = seed_gateway(gateway or InMemoryPersistenceGateway())
    index = RetrievalIndex()
    build_retrieval_index(store, index=index, mode=IndexBuildMode.APPLY)
    return index, store


__all__ = [
    "build_demo_index",
    "seed_gateway",
    "records",
    "artifacts",
    "EVIDENCE_STATISTICS",
    "provenance_edges",
]
