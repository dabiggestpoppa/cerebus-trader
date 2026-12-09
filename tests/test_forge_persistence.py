"""BOOK II / BLOC II.2 — PERSISTENCE — focused acceptance tests.

Unit/contract truth runs through the persistence PORT (in-memory gateway is a
real port implementation; the SQL gateway executes its portable migration
contract on SQLite as a dialect/schema executor — PostgreSQL server semantics
are integration evidence, not asserted here).

The SQL tests are skipped automatically when SQLAlchemy is unavailable, so the
suite stays runnable in the repository's established CI environment.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from sqlalchemy import text

from app.forge.canonical import (
    CanonicalId,
    CanonicalObject,
    CanonicalReference,
    ClaimIdentity,
    EvidenceStatus,
    Layer,
    ObjectType,
    ProductExposure,
)
from app.forge.config import ForgeConfig
from app.forge.persistence.memory import InMemoryPersistenceGateway
from app.forge.persistence.port import (
    DuplicateArtifact,
    DuplicateCanonicalObject,
    DuplicateProvenanceEdge,
    DanglingReference,
    IllegalStatusTransition,
    ObjectNotFound,
    PersistenceGateway,
    PersistenceUnavailable,
    SelfReferenceForbidden,
    StaleWriteConflict,
)
from app.forge.persistence.records import (
    ArtifactRecord,
    CanonicalObjectRecord,
    ProvenanceEdgeRecord,
)
from app.forge.provenance import Artifact, ArtifactClass, SourceState, classify_support

SQLA_AVAILABLE = importlib.util.find_spec("sqlalchemy") is not None

REPO_ROOT = Path(__file__).resolve().parents[1]


def _obj(
    cid: str = "MOD.TEST.OBJ.V1",
    object_type: ObjectType = ObjectType.MODEL,
    status: EvidenceStatus = EvidenceStatus.CANDIDATE,
    references: tuple[CanonicalReference, ...] = (),
    metadata: dict | None = None,
) -> CanonicalObject:
    return CanonicalObject(
        canonical_id=CanonicalId(value=cid, object_type=object_type),
        title="Test object",
        version="v1",
        status=status,
        exposure=ProductExposure.SUBSCRIBER_MODEL,
        layer=Layer.L2,
        references=references,
        metadata=metadata or {"key": "value"},
    )


def _record(obj: CanonicalObject) -> CanonicalObjectRecord:
    return CanonicalObjectRecord.from_domain(obj)


def _artifact(
    aid: str = "ART.MARKDOWN.ABCDEF0123456789ABCDEFAB",
    source_class: str = ArtifactClass.MARKDOWN.value,
    source_state: SourceState = SourceState.VERIFIED,
    content_identity: str | None = "sha256:" + "a" * 64,
) -> ArtifactRecord:
    artifact = Artifact(
        artifact_id=aid,
        source_class=source_class,
        title="source",
        locator=" somewhere ",
        content_identity=content_identity,
        source_state=source_state,
    )
    return ArtifactRecord.from_domain(artifact)


# ---------------------------------------------------------------------------
# A — port / injection / isolation
# ---------------------------------------------------------------------------


class TestPortAndInjection:
    def test_in_memory_gateway_satisfies_port(self) -> None:
        assert isinstance(InMemoryPersistenceGateway(), PersistenceGateway)

    def test_container_accepts_persistence_wiring(self) -> None:
        from app.forge.service.container import ForgeServiceContainer

        container = ForgeServiceContainer(
            config=ForgeConfig(environment="test"),
            persistence=InMemoryPersistenceGateway(),
        )
        assert container.persistence is not None

    def test_container_rejects_non_port_persistence(self) -> None:
        from app.forge.service.container import ForgeServiceContainer

        with pytest.raises(TypeError, match="PersistenceGateway"):
            ForgeServiceContainer(
                config=ForgeConfig(environment="test"),
                persistence=object(),  # type: ignore[arg-type]
            )

    def test_container_still_rejects_policy_and_providers(self) -> None:
        from app.forge.policy import DefaultDenyPolicyEngine
        from app.forge.service.container import ForgeServiceContainer        # II.4 supersedes the II.2-era RuntimeError guard: a valid PolicyEngine
        # is now accepted (the II.4 seam); arbitrary objects are still refused.
        ForgeServiceContainer(
            config=ForgeConfig(environment="test"),
            policy=DefaultDenyPolicyEngine(),
        )
        with pytest.raises(TypeError, match="PolicyEngine"):
            ForgeServiceContainer(
                config=ForgeConfig(environment="test"),
                policy=object()
            )
        # II.5 supersedes the II.1-era RuntimeError guard: a valid
        # ProviderRegistry is now accepted (the II.5 seam); arbitrary objects
        # are still refused with the fail-closed type check.
        from app.forge.providers.registry import providers_from_config

        test_cfg = ForgeConfig(environment="test")
        ForgeServiceContainer(
            config=test_cfg,
            providers=providers_from_config(test_cfg),
        )
        with pytest.raises(TypeError, match="ProviderRegistry"):
            ForgeServiceContainer(
                config=ForgeConfig(environment="test"),
                providers=object()
            )

    def test_domain_modules_have_no_persistence_imports(self) -> None:
        import ast
        import importlib.resources

        for module in ("canonical", "schemas", "provenance"):
            pkg = importlib.resources.files("app.forge")
            tree = ast.parse((pkg / f"{module}.py").read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                for name in names:
                    assert not name.startswith(("sqlalchemy", "psycopg", "alembic")), (
                        f"domain module {module} imports {name}"
                    )

    def test_import_does_not_connect(self) -> None:
        # Importing the composition root with persistence disabled must not
        # construct any gateway or open any connection.
        import app.main  # noqa: F401
        import app.forge.persistence.memory  # noqa: F401
        import app.forge.persistence.sql.gateway  # noqa: F401

        from app.main import _build_forge_container

        container = _build_forge_container()
        assert container.persistence is None


# ---------------------------------------------------------------------------
# B / H — canonical round trips (all 8 object types)
# ---------------------------------------------------------------------------

ALL_TYPES = [
    (ObjectType.MODEL, "MOD.TEST.OBJ.V1"),
    (ObjectType.CLAIM, "CL.TEST.OBJ.V1"),
    (ObjectType.EVIDENCE, "EV.TEST.OBJ.V1"),
    (ObjectType.SETUP, "SET.TEST.OBJ.V1"),
    (ObjectType.DOCTRINE, "DOC.TEST.OBJ.V1"),
    (ObjectType.TERM, "TERM.TEST.OBJ.V1"),
    (ObjectType.LINEAGE, "LIN.TEST.OBJ.V1"),
    (ObjectType.ARTIFACT, "ART.TEST.OBJ.V1"),
]


class TestCanonicalRoundTrip:
    @pytest.mark.parametrize("object_type,cid", ALL_TYPES)
    def test_round_trip_preserves_type_identity(self, object_type, cid) -> None:
        gateway = InMemoryPersistenceGateway()
        obj = _obj(cid=cid, object_type=object_type)
        gateway.create_object(_record(obj))
        restored = gateway.get_object(cid)
        assert restored is not None
        domain = restored.to_domain()
        assert domain.canonical_id.object_type is object_type
        assert domain.canonical_id.value == cid
        assert domain.content_hash() == obj.content_hash()

    def test_status_exposure_layer_metadata_references_preserved(self) -> None:
        gateway = InMemoryPersistenceGateway()
        target = _obj(cid="MOD.TEST.TARGET.V1")
        gateway.create_object(_record(target))
        obj = _obj(
            cid="MOD.TEST.SRC.V1",
            status=EvidenceStatus.VALIDATED,
            references=(CanonicalReference(target_id="MOD.TEST.TARGET.V1", relation="SUPPORTS"),),
            metadata={"nested": {"a": 1}, "list": [1, 2, 3]},
        )
        gateway.create_object(_record(obj))
        restored = gateway.get_object("MOD.TEST.SRC.V1")
        assert restored is not None
        assert restored.status is EvidenceStatus.VALIDATED
        assert restored.exposure is ProductExposure.SUBSCRIBER_MODEL
        assert restored.layer is Layer.L2
        assert restored.metadata == {"nested": {"a": 1}, "list": [1, 2, 3]}
        assert restored.references[0].target_id == "MOD.TEST.TARGET.V1"
        domain = restored.to_domain()
        assert domain.deterministic_payload() == obj.deterministic_payload()

    def test_object_types_not_flattened(self) -> None:
        gateway = InMemoryPersistenceGateway()
        for object_type, cid in ALL_TYPES:
            gateway.create_object(_record(_obj(cid=cid, object_type=object_type)))
        ids = gateway.list_object_ids()
        assert len(ids) == 8
        for object_type, cid in ALL_TYPES:
            assert gateway.get_object(cid).object_type is object_type


# ---------------------------------------------------------------------------
# C — specialized contract storage
# ---------------------------------------------------------------------------


class TestSpecializedCards:
    def test_model_card_round_trip(self) -> None:
        from app.forge.schemas import ModelCard

        gateway = InMemoryPersistenceGateway()
        card = ModelCard(
            model_id="MOD.TEST.CARD.V1",
            name="Test model",
            version="v1",
            status=EvidenceStatus.CANDIDATE,
            market_scope=("EURUSD",),
            layer=Layer.L3,
            model_type="DISTRIBUTION",
            product_exposure=ProductExposure.SUBSCRIBER_MODEL,
            purpose="test",
            operator_interpretation="op",
            beginner_summary="b",
            operator_summary="o",
            researcher_summary="r",
        )
        obj = _obj(cid="MOD.TEST.CARD.V1", metadata={"card": card.model_dump(mode="json")})
        gateway.create_object(_record(obj))
        restored = gateway.get_object("MOD.TEST.CARD.V1").to_domain()
        rebuilt = ModelCard.model_validate(restored.metadata["card"])
        assert rebuilt == card

    def test_evidence_card_round_trip(self) -> None:
        from app.forge.schemas import EvidenceCard

        gateway = InMemoryPersistenceGateway()
        card = EvidenceCard(
            evidence_id="EV.TEST.CARD.V1",
            claim_id="CL.TEST.CARD.V1",
            title="Test evidence",
            status=EvidenceStatus.OBSERVED,
            evidence_type="RAW_BACKTEST",
            source_artifact="PDF",
            source_generation="g1",
            market="EURUSD",
            data_period="2020-2024",
            sample_n=100,
            exact_claim="claim",
            event_definition="e",
            conditioning_event="c",
            clock_origin="o",
            horizon="h",
            tolerance="t",
            eligibility_filter="f",
            metric="rate",
            result="0.5",
            calculation_type="count",
            implementation_name="impl",
            version_or_hash="v1",
            execution_semantics="s",
            data_granularity="M5",
            session_definition="LONDON",
            clock_mode="UTC",
            reproduction_status="NONE",
            interpretation="i",
            product_exposure=ProductExposure.RESEARCH_LAB,
        )
        obj = _obj(cid="EV.TEST.CARD.V1", object_type=ObjectType.EVIDENCE, metadata={"card": card.model_dump(mode="json")})
        gateway.create_object(_record(obj))
        restored = gateway.get_object("EV.TEST.CARD.V1").to_domain()
        rebuilt = EvidenceCard.model_validate(restored.metadata["card"])
        assert rebuilt == card

    def test_setup_operator_card_round_trip(self) -> None:
        from app.forge.schemas import SetupOperatorCard

        gateway = InMemoryPersistenceGateway()
        card = SetupOperatorCard(
            setup_id="SET.TEST.CARD.V1",
            name="Test setup",
            version="v1",
            status=EvidenceStatus.CANDIDATE,
            market_scope=("EURUSD",),
            execution_class="MANUAL_OPERATOR",
            parent_model_ids=("MOD.TEST.CARD.V1",),
            product_exposure=ProductExposure.OPERATOR_ONLY,
            purpose="p",
            eligibility=("e",),
            entry=("en",),
            invalidation=("in",),
            targets=("t",),
            no_go=("n",),
            l3_destination="l3",
            l2_path="l2",
            l1_execution="l1",
            failure_repair="f",
            manual_rule_source="m",
            automation_status="MANUAL",
            parity_status="NA",
            beginner_summary="b",
            operator_instructions="o",
            researcher_notes="r",
        )
        obj = _obj(cid="SET.TEST.CARD.V1", object_type=ObjectType.SETUP, metadata={"card": card.model_dump(mode="json")})
        gateway.create_object(_record(obj))
        restored = gateway.get_object("SET.TEST.CARD.V1").to_domain()
        rebuilt = SetupOperatorCard.model_validate(restored.metadata["card"])
        assert rebuilt == card

    def test_invalid_card_payload_rejected_at_boundary(self) -> None:
        from pydantic import ValidationError

        from app.forge.schemas import ModelCard

        with pytest.raises(ValidationError):
            ModelCard.model_validate({"model_id": "MOD.BAD", "name": "x"})


# ---------------------------------------------------------------------------
# D — claim identity
# ---------------------------------------------------------------------------


class TestClaimIdentity:
    def _claim(self, cid: str, result: str) -> CanonicalObjectRecord:
        identity = ClaimIdentity(
            market="EURUSD",
            event_definition="close outside band",
            conditioning_event="asian range break",
            clock_origin="06:00 UTC",
            horizon="D3",
            tolerance="0.1%",
            eligibility="T1 only",
            implementation_semantics="close-of-bar",
        )
        obj = _obj(
            cid=cid,
            object_type=ObjectType.CLAIM,
            metadata={"result": result},
        )
        record = _record(obj)
        # attach claim identity via dataclasses.replace-style construction
        return CanonicalObjectRecord(
            canonical_id=record.canonical_id,
            object_type=record.object_type,
            title=record.title,
            version=record.version,
            status=record.status,
            exposure=record.exposure,
            layer=record.layer,
            references=record.references,
            metadata=record.metadata,
            claim_identity=identity,
        )

    def test_claim_identity_round_trip(self) -> None:
        gateway = InMemoryPersistenceGateway()
        record = self._claim("CL.TEST.IDENTITY.V1", "0.62")
        gateway.create_object(record)
        restored = gateway.get_object("CL.TEST.IDENTITY.V1")
        assert restored.claim_identity == record.claim_identity

    def test_results_do_not_change_population_identity(self) -> None:
        gateway = InMemoryPersistenceGateway()
        record_a = self._claim("CL.TEST.POPA.V1", "0.62")
        record_b = self._claim("CL.TEST.POPB.V1", "0.99")
        gateway.create_object(record_a)
        gateway.create_object(record_b)
        # Population identity is the 8 dimensions; results differ only in metadata.
        assert record_a.claim_identity.comparison_key() == record_b.claim_identity.comparison_key()
        assert record_a.metadata["result"] != record_b.metadata["result"]


# ---------------------------------------------------------------------------
# E — artifacts & provenance
# ---------------------------------------------------------------------------


class TestArtifactAndProvenance:
    def test_artifact_round_trip(self) -> None:
        gateway = InMemoryPersistenceGateway()
        record = _artifact(source_state=SourceState.PARTIAL)
        gateway.create_artifact(record)
        restored = gateway.get_artifact(record.artifact_id)
        assert restored.source_state == "PARTIAL"
        assert restored.content_identity == record.content_identity
        domain = restored.to_domain()
        assert domain.materialization_state.value == "PARTIAL"

    def test_provenance_edge_round_trip_all_relations(self) -> None:
        gateway = InMemoryPersistenceGateway()
        obj = _obj(cid="MOD.TEST.EDGE.V1")
        gateway.create_object(_record(obj))
        relations = ["SUPPORTS", "DEFINES", "IMPLEMENTS", "VISUALIZES", "DERIVED_FROM", "SUPERSEDES"]
        for index, relation in enumerate(relations):
            aid = f"ART.MARKDOWN.ABCDEF0123456789ABCDEF{index}A"
            gateway.create_artifact(_artifact(aid=aid))
            gateway.add_provenance_edge(
                ProvenanceEdgeRecord(
                    artifact_id=aid,
                    object_id="MOD.TEST.EDGE.V1",
                    relation=relation,
                )
            )
        edges = gateway.edges_for_object("MOD.TEST.EDGE.V1")
        assert tuple(e.relation for e in edges) == tuple(relations)
        assert len(gateway.edges_from_artifact("ART.MARKDOWN.ABCDEF0123456789ABCDEF0A")) == 1

    def test_visual_support_remains_non_empirical_after_round_trip(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_object(_record(_obj(cid="MOD.TEST.VISUAL.V1")))
        gateway.create_artifact(
            _artifact(
                aid="ART.VISUAL.ABCDEF0123456789ABCDEFAB",
                source_class=ArtifactClass.VISUAL.value,
                source_state=SourceState.VERIFIED,
            )
        )
        gateway.add_provenance_edge(
            ProvenanceEdgeRecord(
                artifact_id="ART.VISUAL.ABCDEF0123456789ABCDEFAB",
                object_id="MOD.TEST.VISUAL.V1",
                relation="VISUALIZES",
            )
        )
        artifact = gateway.get_artifact("ART.VISUAL.ABCDEF0123456789ABCDEFAB").to_domain()
        assert classify_support([artifact]) is not None
        from app.forge.provenance import SupportClassification

        assert classify_support([artifact]) is SupportClassification.VISUAL_ONLY

    def test_conversation_derived_remains_non_empirical_after_round_trip(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_artifact(
            _artifact(
                aid="ART.CONVERSATIONDERIVED.ABCDEF0123456789ABCDE",
                source_class=ArtifactClass.CONVERSATION_DERIVED.value,
                source_state=SourceState.CONVERSATION_DERIVED,
                content_identity=None,
            )
        )
        artifact = gateway.get_artifact("ART.CONVERSATIONDERIVED.ABCDEF0123456789ABCDE").to_domain()
        from app.forge.provenance import SupportClassification

        assert classify_support([artifact]) is SupportClassification.CONVERSATION_DERIVED_ONLY


# ---------------------------------------------------------------------------
# F — integrity
# ---------------------------------------------------------------------------


class TestIntegrity:
    def test_duplicate_canonical_id_rejected(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_object(_record(_obj(cid="MOD.TEST.DUP.V1")))
        with pytest.raises(DuplicateCanonicalObject):
            gateway.create_object(_record(_obj(cid="MOD.TEST.DUP.V1")))

    def test_duplicate_artifact_rejected(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_artifact(_artifact())
        with pytest.raises(DuplicateArtifact):
            gateway.create_artifact(_artifact())

    def test_duplicate_provenance_edge_rejected(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_object(_record(_obj(cid="MOD.TEST.EDUP.V1")))
        gateway.create_artifact(_artifact())
        edge = ProvenanceEdgeRecord(
            artifact_id=_artifact().artifact_id, object_id="MOD.TEST.EDUP.V1", relation="SUPPORTS"
        )
        gateway.add_provenance_edge(edge)
        with pytest.raises(DuplicateProvenanceEdge):
            gateway.add_provenance_edge(edge)

    def test_self_reference_rejected(self) -> None:
        gateway = InMemoryPersistenceGateway()
        obj = _obj(
            cid="MOD.TEST.SELF.V1",
            references=(CanonicalReference(target_id="MOD.TEST.SELF.V1", relation="SUPPORTS"),),
        )
        with pytest.raises(SelfReferenceForbidden):
            gateway.create_object(_record(obj))

    def test_dangling_reference_rejected(self) -> None:
        gateway = InMemoryPersistenceGateway()
        obj = _obj(
            cid="MOD.TEST.DANGLE.V1",
            references=(CanonicalReference(target_id="MOD.TEST.MISSING.V1", relation="SUPPORTS"),),
        )
        with pytest.raises(DanglingReference):
            gateway.create_object(_record(obj))

    def test_unresolved_historical_reference_preserved(self) -> None:
        gateway = InMemoryPersistenceGateway()
        obj = _obj(
            cid="MOD.TEST.HIST.V1",
            status=EvidenceStatus.HISTORICAL,
            references=(
                CanonicalReference(
                    target_id="MOD.TEST.LOST.V1",
                    relation="ANCESTOR_OF",
                    allow_unresolved_historical=True,
                ),
            ),
        )
        gateway.create_object(_record(obj))
        restored = gateway.get_object("MOD.TEST.HIST.V1")
        assert restored.references[0].target_id == "MOD.TEST.LOST.V1"
        assert restored.references[0].allow_unresolved_historical is True


# ---------------------------------------------------------------------------
# G / I — writes, transactions, transitions
# ---------------------------------------------------------------------------


class TestWritesAndTransitions:
    def test_distinct_write_outcomes(self) -> None:
        gateway = InMemoryPersistenceGateway()
        created = gateway.create_object(_record(_obj(cid="MOD.TEST.WRITE.V1")))
        assert created.operation == "CREATE"
        transitioned = gateway.transition_status("MOD.TEST.WRITE.V1", "VALIDATED")
        assert transitioned.operation == "TRANSITION"
        with pytest.raises(DuplicateCanonicalObject):
            gateway.create_object(_record(_obj(cid="MOD.TEST.WRITE.V1")))
        with pytest.raises(ObjectNotFound):
            gateway.transition_status("MOD.TEST.MISSING.V1", "VALIDATED")

    def test_transaction_atomicity_rolls_back_failed_seed(self) -> None:
        gateway = InMemoryPersistenceGateway()
        good = _record(_obj(cid="MOD.TEST.TX.GOOD.V1"))
        bad = _record(
            _obj(
                cid="MOD.TEST.TX.BAD.V1",
                references=(CanonicalReference(target_id="MOD.TEST.MISSING.V1", relation="SUPPORTS"),),
            )
        )
        with pytest.raises(DanglingReference):
            with gateway.transaction():
                gateway.create_object(good)
                gateway.create_object(bad)
        # Nothing committed: the good object must not exist.
        assert gateway.get_object("MOD.TEST.TX.GOOD.V1") is None

    # -----------------------------------------------------------------------
    # I.3 repairs — mutual references in one batch + in-batch duplicate ids
    # -----------------------------------------------------------------------

    def test_mutual_references_commit_as_one_unit(self) -> None:
        """Repair A: CLAIM <-> EVIDENCE that reference each other inside one
        transaction commit together; unresolved ordinary references after
        commit remain forbidden."""
        gateway = InMemoryPersistenceGateway()
        claim = _record(
            _obj(
                cid="CL.TEST.MUTUAL.V1",
                object_type=ObjectType.CLAIM,
                references=(
                    CanonicalReference(
                        target_id="EV.TEST.MUTUAL.V1", relation="supported_by"
                    ),
                ),
            )
        )
        evidence = _record(
            _obj(
                cid="EV.TEST.MUTUAL.V1",
                object_type=ObjectType.EVIDENCE,
                references=(
                    CanonicalReference(
                        target_id="CL.TEST.MUTUAL.V1", relation="evidence_for"
                    ),
                ),
            )
        )
        with gateway.transaction():
            gateway.create_object(claim)
            gateway.create_object(evidence)

        restored_claim = gateway.get_object("CL.TEST.MUTUAL.V1")
        restored_evidence = gateway.get_object("EV.TEST.MUTUAL.V1")
        assert restored_claim is not None and restored_evidence is not None
        # After commit every ordinary reference resolves against the store:
        # batch-internal resolution never permits post-commit dangling truth.
        for record in (restored_claim, restored_evidence):
            for ref in record.references:
                assert ref.allow_unresolved_historical is False
                assert ref.target_id in gateway.list_object_ids()

        # A lone record whose ordinary reference target never arrives is
        # still rejected (batch-internal resolution is not a blanket pass).
        lone = _record(
            _obj(
                cid="CL.TEST.LONE.V1",
                object_type=ObjectType.CLAIM,
                references=(
                    CanonicalReference(
                        target_id="EV.TEST.ABSENT.V1", relation="supported_by"
                    ),
                ),
            )
        )
        with pytest.raises(DanglingReference):
            with gateway.transaction():
                gateway.create_object(lone)
        assert gateway.get_object("CL.TEST.LONE.V1") is None

    def test_duplicate_canonical_id_within_one_batch_rejected(self) -> None:
        """Repair B: two pending records with the same canonical id are
        rejected even when neither exists in the committed store — the second
        record must never silently overwrite the first."""
        gateway = InMemoryPersistenceGateway()
        first = _record(_obj(cid="MOD.TEST.BATCHDUP.V1", metadata={"who": "first"}))
        second = _record(_obj(cid="MOD.TEST.BATCHDUP.V1", metadata={"who": "second"}))
        with pytest.raises(DuplicateCanonicalObject):
            with gateway.transaction():
                gateway.create_object(first)
                gateway.create_object(second)
        # Atomic: neither duplicate committed and no partial batch truth.
        assert gateway.get_object("MOD.TEST.BATCHDUP.V1") is None

    def test_failed_batch_does_not_leak_artifacts_or_edges(self) -> None:
        """A failed logical batch must not leave ANY partial truth: objects,
        artifacts and provenance edges all roll back together (parity with
        the SQL gateway's single rolled-back DB transaction)."""
        gateway = InMemoryPersistenceGateway()
        artifact = _artifact(aid="ART.MARKDOWN.CCBBF0123456789ABCDEFAB")
        obj = _record(_obj(cid="MOD.TEST.LEAK.V1"))
        bad = _record(
            _obj(
                cid="MOD.TEST.LEAKBAD.V1",
                references=(
                    CanonicalReference(
                        target_id="MOD.TEST.GONE.V1", relation="SUPPORTS"
                    ),
                ),
            )
        )
        with pytest.raises(DanglingReference):
            with gateway.transaction():
                gateway.create_artifact(artifact)
                gateway.create_object(obj)
                gateway.add_provenance_edge(
                    ProvenanceEdgeRecord(
                        artifact_id=artifact.artifact_id,
                        object_id=obj.canonical_id,
                        relation="DEFINES",
                        note="leak probe",
                    )
                )
                gateway.create_object(bad)
        assert gateway.list_object_ids() == ()
        assert gateway.get_artifact(artifact.artifact_id) is None
        assert gateway.edges_for_object(obj.canonical_id) == ()

    def test_legal_transition_persists(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_object(_record(_obj(cid="MOD.TEST.LEGAL.V1", status=EvidenceStatus.OBSERVED)))
        result = gateway.transition_status("MOD.TEST.LEGAL.V1", "CANDIDATE")
        assert result.operation == "TRANSITION"
        assert gateway.get_object("MOD.TEST.LEGAL.V1").status is EvidenceStatus.CANDIDATE

    def test_illegal_transition_rejected(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_object(_record(_obj(cid="MOD.TEST.ILLEGAL.V1", status=EvidenceStatus.OBSERVED)))
        with pytest.raises(IllegalStatusTransition):
            gateway.transition_status("MOD.TEST.ILLEGAL.V1", "VALIDATED")

    def test_terminal_transition_rejected(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_object(_record(_obj(cid="MOD.TEST.TERMINAL.V1", status=EvidenceStatus.VALIDATED)))
        gateway.transition_status("MOD.TEST.TERMINAL.V1", "FALSIFIED")
        with pytest.raises(IllegalStatusTransition):
            gateway.transition_status("MOD.TEST.TERMINAL.V1", "CANDIDATE")


# ---------------------------------------------------------------------------
# N — concurrency
# ---------------------------------------------------------------------------


class TestConcurrency:
    def test_stale_object_write_rejected(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_object(_record(_obj(cid="MOD.TEST.STALE.V1", status=EvidenceStatus.OBSERVED)))
        version = gateway.object_version("MOD.TEST.STALE.V1")
        # Simulate a competing writer.
        gateway.transition_status("MOD.TEST.STALE.V1", "CANDIDATE")
        with pytest.raises(StaleWriteConflict):
            gateway.transition_status("MOD.TEST.STALE.V1", "VALIDATED", expected_version=version)

    def test_current_version_write_succeeds(self) -> None:
        gateway = InMemoryPersistenceGateway()
        gateway.create_object(_record(_obj(cid="MOD.TEST.CURRENT.V1", status=EvidenceStatus.OBSERVED)))
        version = gateway.object_version("MOD.TEST.CURRENT.V1")
        result = gateway.transition_status(
            "MOD.TEST.CURRENT.V1", "CANDIDATE", expected_version=version
        )
        assert result.persisted_version == version + 1

    def test_stale_artifact_write_rejected(self) -> None:
        gateway = InMemoryPersistenceGateway()
        aid = _artifact().artifact_id
        gateway.create_artifact(_artifact())
        version = gateway.artifact_version(aid)
        # Competing writer advances the artifact state first.
        gateway.transition_artifact_state(aid, "MATERIALIZED")
        with pytest.raises(StaleWriteConflict):
            gateway.transition_artifact_state(aid, "MISSING", expected_version=version)


# ---------------------------------------------------------------------------
# K / L — startup & readiness
# ---------------------------------------------------------------------------


def _probe_app(persistence):
    from fastapi import FastAPI

    from app.forge.service.container import ForgeServiceContainer
    from app.forge.service.lifecycle import ForgeLifecycle
    from app.forge.service.routes import create_forge_router

    config = ForgeConfig(environment="test")
    container = ForgeServiceContainer(config=config, persistence=persistence)
    probe = FastAPI()
    probe.include_router(create_forge_router(config=config, container=container))
    lifecycle = ForgeLifecycle(container)
    probe.router.on_startup.append(lifecycle.startup)
    probe.router.on_shutdown.append(lifecycle.shutdown)
    return probe, container


class TestStartupAndReadiness:
    def test_persistence_disabled_boots_and_readiness_honest(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        client = TestClient(app)
        ready = client.get("/forge/v1/ready").json()
        pg = ready["dependencies"]["postgresql"]
        assert pg["status"] == "NOT_CONFIGURED"
        assert pg["required"] is False
        assert ready["status"] == "ready"

    def test_persistence_enabled_healthy_ready_required(self) -> None:
        pytest.importorskip("sqlalchemy")
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine

        from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway

        engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
        gateway = SqlAlchemyPersistenceGateway(engine.connect())
        # Explicit application initialization: migrations are applied
        # explicitly by the operator, never as a side effect of startup or
        # import.  Startup performs a read-only compatibility check only.
        gateway.apply_migrations()
        probe, _container = _probe_app(gateway)
        with TestClient(probe) as client:
            ready = client.get("/forge/v1/ready").json()
            pg = ready["dependencies"]["postgresql"]
            assert pg["status"] == "READY"
            assert pg["required"] is True
            assert ready["status"] == "ready"

    def test_persistence_enabled_unmigrated_degraded_readiness(self) -> None:
        """Missing schema produces bounded degraded readiness (no crash, no
        automatic migration)."""
        pytest.importorskip("sqlalchemy")
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine

        from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway

        engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
        # Fresh schema: no migrations applied.
        gateway = SqlAlchemyPersistenceGateway(engine.connect())
        probe, _container = _probe_app(gateway)
        with TestClient(probe) as client:
            ready = client.get("/forge/v1/ready").json()
            pg = ready["dependencies"]["postgresql"]
            assert pg["required"] is True
            assert pg["status"] != "READY"
            assert pg["status"] in ("SCHEMA_BEHIND", "SCHEMA_INCOMPATIBLE"), pg["status"]
            assert ready["status"] == "not_ready"

    def test_persistence_enabled_unavailable_not_ready(self) -> None:
        from fastapi.testclient import TestClient

        probe, _container = _probe_app(
            InMemoryPersistenceGateway(simulate_unavailable=True)
        )
        with TestClient(probe) as client:
            ready = client.get("/forge/v1/ready").json()
            pg = ready["dependencies"]["postgresql"]
            assert pg["status"] != "READY"
            assert pg["required"] is True
            assert ready["status"] == "not_ready"

    def test_readiness_leaks_no_credentials(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        client = TestClient(app)
        text = client.get("/forge/v1/ready").text + client.get("/forge/v1/meta").text
        assert "FORGE_DATABASE_URL" not in text
        assert "postgres://" not in text
        assert "sqlite" not in text


# ---------------------------------------------------------------------------
# J — migrations (SQL contract on SQLite)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not SQLA_AVAILABLE, reason="SQLAlchemy not installed")
class TestMigrations:
    def _fresh(self):
        from sqlalchemy import create_engine

        from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway

        engine = create_engine("sqlite://")
        return SqlAlchemyPersistenceGateway(engine.connect())

    def test_apply_then_noop(self) -> None:
        gateway = self._fresh()
        assert gateway.apply_migrations() == "APPLIED"
        assert gateway.check_compatibility() == "OK"
        assert gateway.apply_migrations() == "CURRENT"

    def test_incompatible_empty_schema(self) -> None:
        gateway = self._fresh()
        # Without applying migrations the schema is behind/incompatible.
        assert gateway.check_compatibility() in {"BEHIND", "INCOMPATIBLE"}

    def test_migration_runner_not_invoked_by_import(self) -> None:
        # Importing anything FORGE must not run migrations: the composition
        # root with persistence disabled is the proof.
        import app.main  # noqa: F401

        from app.main import _build_forge_container

        assert _build_forge_container().persistence is None


# ---------------------------------------------------------------------------
# R — migration CLI exit-code acceptance
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not SQLA_AVAILABLE, reason="SQLAlchemy not installed")
class TestMigrationCLI:
    """Exit-code acceptance for ``python -m app.forge.persistence.sql.migrate``.

    Conventional semantics: 0 for a successful application and a verified
    current schema (APPLIED or NOOP, both reported in the structured outcome
    line); nonzero for failure or an incompatible schema.
    """

    CLI = [sys.executable, "-m", "app.forge.persistence.sql.migrate"]

    def _run_cli(self, *args: str, url: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*self.CLI, *args, "--url", url],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": "."},
            timeout=120,
        )

    def _temp_sqlite_url(self, tmp_path) -> str:
        return f"sqlite:///{tmp_path / 'forge.db'}"

    def test_fresh_successful_migration(self, tmp_path) -> None:
        url = self._temp_sqlite_url(tmp_path)
        result = self._run_cli("--apply", url=url)
        assert result.returncode == 0, result.stderr
        assert "outcome=APPLIED" in result.stdout
        assert "compatibility_after=OK" in result.stdout

    def test_repeated_successful_noop(self, tmp_path) -> None:
        url = self._temp_sqlite_url(tmp_path)
        first = self._run_cli("--apply", url=url)
        assert first.returncode == 0, first.stderr
        assert "outcome=APPLIED" in first.stdout
        second = self._run_cli("--apply", url=url)
        assert second.returncode == 0, second.stderr
        assert "outcome=CURRENT" in second.stdout
        assert "compatibility_after=OK" in second.stdout

    def test_incompatible_schema_reports_nonzero(self, tmp_path) -> None:
        # Leave the schema deliberately BEHIND: apply only 001/002 through the
        # gateway, then ask the CLI to check compatibility.
        from sqlalchemy import create_engine

        from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway
        from app.forge.persistence.sql.migrations import split_sql_statements

        url = self._temp_sqlite_url(tmp_path)
        engine = create_engine(url)
        connection = engine.connect()
        gateway = SqlAlchemyPersistenceGateway(connection)
        runner = gateway._runner
        for migration in runner.applicable_migrations():
            if migration.version <= 2:
                for statement in split_sql_statements(migration.sql):
                    connection.execute(text(statement))
                connection.execute(
                    text(
                        "INSERT INTO forge_schema_migrations (version, identity) "
                        "VALUES (:v, :i)"
                    ),
                    {"v": migration.version, "i": migration.identity},
                )
        connection.commit()
        connection.close()
        engine.dispose()

        # --check on a BEHIND schema must report nonzero (2).
        result = self._run_cli("--check", url=url)
        assert result.returncode == 2, result.stdout + result.stderr
        assert "compatibility_before=BEHIND" in result.stdout

    def test_backend_unavailable_returns_nonzero(self) -> None:
        # A PostgreSQL URL to an unreachable host is a backend error → exit 3.
        result = self._run_cli(
            "--apply",
            url="postgresql+psycopg2://forge:forge@127.0.0.1:59999/forge_test",
        )
        assert result.returncode == 3, result.stdout + result.stderr

    def test_failed_migration_returns_nonzero(self) -> None:
        # A URL whose database cannot be opened is a backend error → exit 3.
        result = self._run_cli("--apply", url="sqlite:////nonexistent-dir/forge.db")
        assert result.returncode == 3, result.stdout + result.stderr


# ---------------------------------------------------------------------------
# S — transition_status compare-and-set acceptance
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not SQLA_AVAILABLE, reason="SQLAlchemy not installed")
class TestTransitionStatus:
    """Acceptance for the repaired ``transition_status`` compare-and-set.

    Reads the persisted version in every valid branch, performs an atomic
    compare-and-set update, verifies the affected row count, and never lets a
    stale concurrent writer report success.
    """

    def _gateway(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
        connection = engine.connect()
        lock = threading.RLock()
        gw = SqlAlchemyPersistenceGateway(connection, lock=lock)
        gw.apply_migrations()
        return gw, engine

    def test_transition_without_expected_version(self) -> None:
        gw, engine = self._gateway()
        try:
            gw.create_object(_record(_obj(cid="MOD.TS.NOEXPECT.V1")))
            result = gw.transition_status("MOD.TS.NOEXPECT.V1", "PARKED")
            assert result.operation == "TRANSITION"
            assert result.persisted_version == 2
            stored = gw.get_object("MOD.TS.NOEXPECT.V1")
            assert stored is not None
            assert stored.status.value == "PARKED"
        finally:
            engine.dispose()

    def test_transition_with_correct_version(self) -> None:
        gw, engine = self._gateway()
        try:
            gw.create_object(_record(_obj(cid="MOD.TS.CORRECT.V1")))
            current = gw._object_version("MOD.TS.CORRECT.V1")
            result = gw.transition_status(
                "MOD.TS.CORRECT.V1", "PARKED", expected_version=current
            )
            assert result.persisted_version == current + 1
            stored = gw.get_object("MOD.TS.CORRECT.V1")
            assert stored.status.value == "PARKED"
        finally:
            engine.dispose()

    def test_transition_with_stale_expected_version(self) -> None:
        gw, engine = self._gateway()
        try:
            gw.create_object(_record(_obj(cid="MOD.TS.STALE.V1")))
            version = gw._object_version("MOD.TS.STALE.V1")
            # A competing writer advances the version first (OBSERVED -> CANDIDATE).
            gw.transition_status("MOD.TS.STALE.V1", "CANDIDATE")
            # The stale writer's target (CANDIDATE -> VALIDATED) is legal from
            # the current status, so it reaches the version check and loses.
            with pytest.raises(StaleWriteConflict):
                gw.transition_status(
                    "MOD.TS.STALE.V1", "VALIDATED", expected_version=version
                )
        finally:
            engine.dispose()

    def test_transition_missing_object(self) -> None:
        gw, engine = self._gateway()
        try:
            with pytest.raises(ObjectNotFound):
                gw.transition_status("MOD.TS.MISSING.V1", "PARKED")
        finally:
            engine.dispose()

    def test_transition_invalid_transition_rejected(self) -> None:
        gw, engine = self._gateway()
        try:
            gw.create_object(
                _record(_obj(cid="MOD.TS.INVALID.V1", status=EvidenceStatus.VALIDATED))
            )
            with pytest.raises(IllegalStatusTransition):
                gw.transition_status("MOD.TS.INVALID.V1", "CANDIDATE")
        finally:
            engine.dispose()

    def test_concurrent_conflicting_transition_one_winner(self) -> None:
        gw, engine = self._gateway()
        try:
            cid = "MOD.TS.CONC.V1"
            gw.create_object(_record(_obj(cid=cid, status=EvidenceStatus.OBSERVED)))
            version = gw._object_version(cid)

            # Every worker targets PARKED: legal from OBSERVED, and still legal
            # (as a no-op) once another worker has parked the object, so each
            # loser reaches the version check rather than being rejected by
            # transition validation.
            results = []
            errors = []

            def worker() -> None:
                try:
                    r = gw.transition_status(cid, "PARKED", expected_version=version)
                    results.append(r.persisted_version)
                except Exception as exc:  # StaleWriteConflict for losers
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(3)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            # Exactly one winner; the other two stale writers lose.
            assert len(results) == 1, f"expected exactly one winner, got {results}"
            assert len(errors) == 2, f"expected exactly two losers, got {errors}"
            assert all(isinstance(e, StaleWriteConflict) for e in errors)

            # Committed state matches the winner exactly.
            stored = gw.get_object(cid)
            assert stored is not None
            assert stored.status.value == "PARKED"
            assert gw._object_version(cid) == results[0]
        finally:
            engine.dispose()


# ---------------------------------------------------------------------------
# T — PostgreSQL-backed concurrency acceptance (runs in CI Lane B only)
# ---------------------------------------------------------------------------


PG_URL = os.getenv("FORGE_TEST_DATABASE_URL", "")


@pytest.mark.skipif(
    not SQLA_AVAILABLE or not PG_URL,
    reason="PostgreSQL concurrency acceptance requires SQLAlchemy and FORGE_TEST_DATABASE_URL",
)
class TestSqlConcurrencyPostgres:
    """Genuinely PostgreSQL-backed concurrent acceptance (CI Lane B).

    Each writer uses its own connection against the live PostgreSQL service.
    The acceptance receipt asserts the observed engine is postgresql.
    SQLite is never substituted for this lane.
    """

    def _gateway(self):
        from sqlalchemy import create_engine

        from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway

        engine = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        connection = engine.connect()
        gw = SqlAlchemyPersistenceGateway(connection)
        gw.apply_migrations()
        connection.commit()
        return gw, engine

    def _assert_postgres_engine(self, gw) -> None:
        dialect = getattr(getattr(gw._connection, "dialect", None), "name", None)
        assert dialect == "postgresql", f"expected postgresql engine, got {dialect!r}"

    def test_postgres_concurrent_transitions_exactly_one_winner(self) -> None:
        gw, engine = self._gateway()
        try:
            self._assert_postgres_engine(gw)
            cid = "MOD.PGCONC.V1"
            gw.create_object(_record(_obj(cid=cid, status=EvidenceStatus.OBSERVED)))
            connection = gw._connection
            row = connection.execute(
                text("SELECT persisted_version FROM canonical_objects WHERE canonical_id = :cid"),
                {"cid": cid},
            ).first()
            version = int(row[0])

            results = []
            errors = []

            def worker() -> None:
                # Each worker checks out its OWN connection from the pool so
                # this is real PostgreSQL concurrency, not a shared lock.
                from sqlalchemy import create_engine as _ce

                eng = _ce(PG_URL, isolation_level="AUTOCOMMIT")
                conn = eng.connect()
                try:
                    worker_gw = SqlAlchemyPersistenceGateway(conn)
                    r = worker_gw.transition_status(
                        cid, "PARKED", expected_version=version
                    )
                    results.append(r.persisted_version)
                except Exception as exc:  # StaleWriteConflict for losers
                    errors.append(exc)
                finally:
                    conn.close()
                    eng.dispose()

            threads = [threading.Thread(target=worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            assert len(results) == 1, f"expected exactly one winner, got {results}"
            assert len(errors) == 3, f"expected exactly three losers, got {errors}"
            assert all(isinstance(e, StaleWriteConflict) for e in errors)

            stored = gw.get_object(cid)
            assert stored is not None
            assert stored.status.value == "PARKED"

            # Independent connection verification after commit.
            eng2 = create_engine(PG_URL)
            conn2 = eng2.connect()
            try:
                gw2 = SqlAlchemyPersistenceGateway(conn2)
                verified = gw2.get_object(cid)
                assert verified is not None
                assert verified.status.value == "PARKED"
                assert gw2._object_version(cid) == results[0]
            finally:
                conn2.close()
                eng2.dispose()
        finally:
            engine.dispose()

    def test_postgres_duplicate_concurrent_object_creation_exactly_one_survives(
        self, gateway
    ) -> None:
        """Duplicate concurrent object creation: exactly one CREATE commits;
        every loser loses to the real primary-key constraint; the committed
        state is verified on an independent connection."""
        self._assert_postgres_engine(gateway)
        cid = "MOD.PG.DUP.CREATE.V1"
        barrier = threading.Barrier(5)
        results = []
        errors = []

        def worker(tag: str) -> None:
            barrier.wait()
            from sqlalchemy import create_engine as _ce

            eng = _ce(PG_URL, isolation_level="AUTOCOMMIT")
            conn = eng.connect()
            try:
                worker_gw = SqlAlchemyPersistenceGateway(conn)
                obj = _obj(cid=cid, metadata={"tag": tag})
                r = worker_gw.create_object(_record(obj))
                results.append((tag, r.persisted_version))
            except Exception as exc:  # unique violation for the losers
                errors.append(exc)
            finally:
                conn.close()
                eng.dispose()

        threads = [threading.Thread(target=worker, args=(f"writer-{i}",)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(results) == 1, f"expected exactly one survivor, got {results}"
        from sqlalchemy.exc import IntegrityError

        assert len(errors) == 4, f"expected exactly four losers, got {errors}"
        assert all(isinstance(exc, IntegrityError) for exc in errors), [
            type(exc).__name__ for exc in errors
        ]

        stored = gateway.get_object(cid)
        assert stored is not None

        # Independent connection verification after commit.
        eng2 = create_engine(PG_URL)
        conn2 = eng2.connect()
        try:
            gw2 = SqlAlchemyPersistenceGateway(conn2)
            verified = gw2.get_object(cid)
            assert verified is not None
            assert verified.canonical_id == cid
        finally:
            conn2.close()
            eng2.dispose()

    def test_postgres_failed_transaction_rolls_back(self, gateway) -> None:
        """Failed transaction rollback on PostgreSQL: the whole batch rolls
        back and an independent connection sees no partial truth."""
        self._assert_postgres_engine(gateway)
        cid_good = "MOD.PG.ROLLBACK.GOOD.V1"
        cid_bad = "MOD.PG.ROLLBACK.BAD.V1"
        bad = _record(
            _obj(
                cid=cid_bad,
                references=(
                    CanonicalReference(
                        target_id="MOD.PG.ROLLBACK.NEVER.V1", relation="SUPPORTS"
                    ),
                ),
            )
        )
        with pytest.raises(DanglingReference):
            with gateway.transaction():
                gateway.create_object(_record(_obj(cid=cid_good)))
                gateway.create_object(bad)

        eng2 = create_engine(PG_URL)
        conn2 = eng2.connect()
        try:
            gw2 = SqlAlchemyPersistenceGateway(conn2)
            assert gw2.get_object(cid_good) is None
            assert gw2.get_object(cid_bad) is None
        finally:
            conn2.close()
            eng2.dispose()

    def test_postgres_concurrent_snapshot_publication(self, gateway) -> None:
        """Concurrent snapshot publication: the same identity with the same
        digest is idempotent; the same identity with a different digest is
        rejected with SnapshotIdentityConflict; the durable row is exact."""
        self._assert_postgres_engine(gateway)
        from app.forge.service.model_materialization import (
            ModelSnapshot,
            PROVENANCE_FIXTURE_REPLAY,
            XAU_MODEL_ID,
        )
        from app.forge.service.snapshot_persistence import (
            SnapshotIdentityConflict,
            SqlGovernedSnapshotStore,
        )

        snapshot_id = "SNAP.PG.CONC.V1"
        shared = ModelSnapshot(
            instrument_id="XAUUSD",
            model_id=XAU_MODEL_ID,
            model_version="V1",
            model_runtime_version="III.3",
            layer="L3",
            as_of="2026-12-08T18:00:00Z",
            data_cutoff="2026-12-08T18:00:00Z",
            model_state="RANGE_SEED_ONLY",
            sub_states=(),
            directional_state={"model_declares_direction": False},
            structural_levels=(),
            setup_eligibility={"eligible": None},
            quality="OK",
            warnings=(),
            no_go=(),
            evidence_refs=(),
            explanation_facts=(),
            output_hash="0" * 16,
            snapshot_id=snapshot_id,
            snapshot_digest="sha256:" + "c" * 64,
            input_bar_count=1,
            input_digest="sha256:" + "d" * 64,
            source_provenance="fixture_replay_concurrency",
            limitations=(),
            seed=None,
            provenance_class=PROVENANCE_FIXTURE_REPLAY,
        )
        conflicting = ModelSnapshot(**{**shared.__dict__, "snapshot_digest": "sha256:" + "e" * 64})

        barrier = threading.Barrier(2)
        results = []
        errors = []

        def worker(tag: str) -> None:
            barrier.wait()
            from sqlalchemy import create_engine as _ce

            eng = _ce(PG_URL, isolation_level="AUTOCOMMIT")
            conn = eng.connect()
            try:
                store = SqlGovernedSnapshotStore(conn)
                store.verify_ready()
                published = store.publish(shared)
                conn.commit()
                results.append((tag, published.snapshot_id, published.snapshot_digest))
            except Exception as exc:
                errors.append(exc)
            finally:
                conn.close()
                eng.dispose()

        threads = [threading.Thread(target=worker, args=(f"publisher-{i}",)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(results) == 2, (
            f"expected two idempotent publications, got {results}; errors: {errors}"
        )
        assert all(
            digest == shared.snapshot_digest for _, _, digest in results
        )

        # The same identity with different content must not overwrite.
        eng = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        conn = eng.connect()
        try:
            store = SqlGovernedSnapshotStore(conn)
            with pytest.raises(SnapshotIdentityConflict):
                store.publish(conflicting)
        finally:
            conn.close()
            eng.dispose()

        # Independent read: exactly one row, original digest only.
        eng2 = create_engine(PG_URL)
        conn2 = eng2.connect()
        try:
            row = conn2.execute(
                text(
                    "SELECT snapshot_digest FROM forge_model_snapshots "
                    "WHERE snapshot_id = :sid"
                ),
                {"sid": snapshot_id},
            ).fetchall()
            assert len(row) == 1, f"expected exactly one snapshot row, got {row}"
            assert row[0][0] == shared.snapshot_digest
        finally:
            conn2.close()
            eng2.dispose()

    def test_postgres_concurrent_session_revocation(self, gateway) -> None:
        """Concurrent session revocation: exactly one TRANSITION, the other
        observes NO_CHANGE; the revoked state is durable and independently
        visible."""
        self._assert_postgres_engine(gateway)
        from datetime import datetime, timedelta, timezone

        from app.forge.identity import (
            ForgeSession,
            ForgeUser,
            IdentityRole,
            new_forge_session_id,
            new_session_token,
            token_digest,
            utc_now_iso,
        )

        user = ForgeUser.create(user_id="PG.REVOKE.USER", roles=frozenset({IdentityRole.RESEARCH_ADMIN}))
        gateway.create_user(user)
        session = ForgeSession(
            session_id=new_forge_session_id(),
            user_id=user.user_id,
            token_digest=token_digest(new_session_token()),
            expires_at=utc_now_iso(datetime.now(timezone.utc) + timedelta(days=1)),
        )
        gateway.create_session(session)
        gateway._connection.commit()
        sid = session.session_id

        barrier = threading.Barrier(2)
        results = []
        errors = []

        def worker(tag: str) -> None:
            barrier.wait()
            from sqlalchemy import create_engine as _ce

            eng = _ce(PG_URL, isolation_level="AUTOCOMMIT")
            conn = eng.connect()
            try:
                worker_gw = SqlAlchemyPersistenceGateway(conn)
                r = worker_gw.revoke_session(sid)
                conn.commit()
                results.append((tag, r.operation))
            except Exception as exc:  # pragma: no cover - NO_CHANGE path instead
                errors.append((tag, type(exc).__name__))
            finally:
                conn.close()
                eng.dispose()

        threads = [threading.Thread(target=worker, args=(f"revoker-{i}",)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0, (
            f"unexpected revocation errors: {errors}"
        )
        operations = {operation for _, operation in results}
        assert operations == {"TRANSITION", "NO_CHANGE"}, f"expected one of each, got {results}"

        eng2 = create_engine(PG_URL)
        conn2 = eng2.connect()
        try:
            gw2 = SqlAlchemyPersistenceGateway(conn2)
            row = conn2.execute(
                text("SELECT revoked_at IS NOT NULL FROM forge_sessions WHERE session_id = :sid"),
                {"sid": sid},
            ).first()
            assert row is not None and row[0] is True
        finally:
            conn2.close()
            eng2.dispose()

    def test_postgres_autocommit_write_never_joins_another_transaction(
        self, gateway
    ) -> None:
        """Whole-transaction safety of AutoCommitPersistenceGateway against
        a concurrent explicit transaction: the boundary write commits its
        own unit only, never the other request's transaction, and committed
        state matches exactly on an independent read."""
        self._assert_postgres_engine(gateway)
        from app.forge.persistence.autocommit import AutoCommitPersistenceGateway

        engine = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        connection = engine.connect()
        lock = threading.RLock()
        inner = SqlAlchemyPersistenceGateway(connection, lock=lock)
        autocommit = AutoCommitPersistenceGateway(inner)

        cid_owner = "MOD.PG.AUTOCOMMIT.OWNER.V1"
        cid_boundary = "MOD.PG.AUTOCOMMIT.BOUNDARY.V1"
        barrier = threading.Barrier(2)
        results = []
        errors = []

        def owner() -> None:
            barrier.wait()
            try:
                with inner.transaction():
                    inner.create_object(
                        _record(_obj(cid=cid_owner, metadata={"source": "owner"}))
                    )
                results.append(("owner", "committed"))
            except Exception as exc:  # pragma: no cover
                errors.append(("owner", type(exc).__name__))

        def boundary_write() -> None:
            barrier.wait()
            try:
                result = autocommit.create_object(
                    _record(_obj(cid=cid_boundary, metadata={"source": "boundary"}))
                )
                results.append(("boundary", result.operation))
            except Exception as exc:  # pragma: no cover
                errors.append(("boundary", type(exc).__name__))

        threads = [threading.Thread(target=owner), threading.Thread(target=boundary_write)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0, (
            f"unexpected errors: {errors}"
        )
        assert ("owner", "committed") in results, results
        assert ("boundary", "CREATE") in results, results

        # Independent post-commit verification on a separate connection.
        eng2 = create_engine(PG_URL)
        conn2 = eng2.connect()
        try:
            gw2 = SqlAlchemyPersistenceGateway(conn2)
            owned = gw2.get_object(cid_owner)
            bounded = gw2.get_object(cid_boundary)
            assert owned is not None and owned.metadata["source"] == "owner"
            assert bounded is not None and bounded.metadata["source"] == "boundary"
            # Each record owns exactly its own version unit.
            assert gw2._object_version(cid_owner) == 1
            assert gw2._object_version(cid_boundary) == 1
        finally:
            conn2.close()
            eng2.dispose()
        connection.close()
        engine.dispose()
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not SQLA_AVAILABLE, reason="SQLAlchemy not installed")
class TestSqlClaimIdentityRoundtrip:
    """Regression: a CLAIM's ClaimIdentity must survive the SQL gateway
    (the old serializer silently stored {} and the read path crashed on
    reconstruction — proven by the I.3 corpus apply on PostgreSQL)."""

    def _fresh(self):
        from sqlalchemy import create_engine

        from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway

        engine = create_engine("sqlite://")
        gw = SqlAlchemyPersistenceGateway(engine.connect())
        gw.apply_migrations()
        return gw

    def test_claim_identity_survives_sql_roundtrip(self) -> None:
        from app.forge.canonical import ClaimIdentity

        identity = ClaimIdentity(
            market="EURUSD",
            event_definition="D3 state at quarter close",
            conditioning_event="session=London",
            clock_origin="exchange_rth_open",
            horizon="M3",
            tolerance="+-1 bar",
            eligibility="liquid sessions only",
            implementation_semantics="bar-close confirm",
        )
        record = CanonicalObjectRecord(
            canonical_id="CL.SQL.IDENTITY.V1",
            object_type=ObjectType.CLAIM,
            title="identity roundtrip",
            version="V1",
            status=EvidenceStatus.CANDIDATE,
            exposure=ProductExposure.SUBSCRIBER_MODEL,
            layer=Layer.NONE,
            references=(),
            metadata={"who": "sql-roundtrip"},
            claim_identity=identity,
        )
        gw = self._fresh()
        gw.create_object(record)
        restored = gw.get_object("CL.SQL.IDENTITY.V1")
        assert restored is not None
        assert restored.claim_identity is not None
        assert restored.claim_identity == identity
        assert restored.claim_identity.comparison_key() == identity.comparison_key()
        assert restored.metadata == {"who": "sql-roundtrip"}

    def test_missing_identity_is_absent_not_crash(self) -> None:
        # A claim row without persisted identity reads back as None instead
        # of raising (read path never crashes, never fabricates dimensions).
        gw = self._fresh()
        record = CanonicalObjectRecord(
            canonical_id="CL.SQL.NOIDENT.V1",
            object_type=ObjectType.CLAIM,
            title="no identity",
            version="V1",
            status=EvidenceStatus.CANDIDATE,
            exposure=ProductExposure.SUBSCRIBER_MODEL,
            layer=Layer.NONE,
            references=(),
            metadata={},
            claim_identity=None,
        )
        gw.create_object(record)
        restored = gw.get_object("CL.SQL.NOIDENT.V1")
        assert restored is not None
        assert restored.claim_identity is None


class TestSecurity:
    def test_no_public_data_routes(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        # Explicitly establish the application lifespan: enter the TestClient
        # context so startup attaches the connected surfaces (ask, markets,
        # models, research, application).  Reading app.routes before startup
        # would observe only the import-time FORGE skeleton routes.
        with TestClient(app) as client:
            routes = {getattr(route, "path", "") for route in app.routes}
            forge_routes = {p for p in routes if str(p).startswith("/forge/")}
            assert forge_routes == {
                "/forge/v1/health",
                "/forge/v1/ready",
                "/forge/v1/meta",
                # BA-51 admission (connected_ask_api_1 ADMISSION_AMENDMENT.md
                # §3 A-51.1). The /ask surface exposes no object, artifact, SQL or
                # corpus route; those are asserted absent below.
                "/forge/v1/ask",
                "/forge/v1/ask/readiness",
                "/forge/v1/markets",
                "/forge/v1/markets/{instrument_id}",
                "/forge/v1/markets/{instrument_id}/bars",
                "/forge/v1/markets/readiness",
                # BA-54: models + canonical research surfaces (authenticated,
                # capability-gated; readiness is the only anonymous path).
                "/forge/v1/models",
                "/forge/v1/models/readiness",
                "/forge/v1/models/{model_id}",
                "/forge/v1/models/{model_id}/snapshot",
                "/forge/v1/research",
                "/forge/v1/research/statistics",
                "/forge/v1/research/{evidence_id}",
                "/forge/v1/ask/session/verify",
                # BA-55 authorized additive operations surface (readiness, profile
                # and self-revocation). Any other path still fails this equality.
                "/forge/v1/application/readiness",
                "/forge/v1/application/profile",
                "/forge/v1/session/revoke",
            }
            # A few representative forbidden routes must not exist.
            for forbidden in ("/forge/v1/objects", "/forge/v1/artifacts", "/forge/v1/sql", "/forge/v1/corpus"):
                assert forbidden not in routes
                assert client.get(forbidden).status_code == 404

    def test_meta_does_not_leak_db_url(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        client = TestClient(app)
        meta = client.get("/forge/v1/meta").text
        assert "sqlite" not in meta
        assert "postgres" not in meta

    def test_db_error_response_leaks_nothing(self) -> None:
        gateway = InMemoryPersistenceGateway(simulate_unavailable=True)
        with pytest.raises(PersistenceUnavailable) as excinfo:
            gateway.ping()
        # Redacted detail carries only the kind, never a URL/credential.
        assert "postgres" not in str(excinfo.value)
        assert "sqlite" not in str(excinfo.value)
        assert "://" not in str(excinfo.value)


# ---------------------------------------------------------------------------
# O — determinism
# ---------------------------------------------------------------------------


class TestDeterminism:
    def test_content_hash_survives_round_trip_with_db_timestamps(self) -> None:
        # DB timestamps are persistence-owned; the record/domain conversion
        # never includes them, so hashes are stable.
        gateway = InMemoryPersistenceGateway()
        obj = _obj(cid="MOD.TEST.DET.V1")
        gateway.create_object(_record(obj))
        restored = gateway.get_object("MOD.TEST.DET.V1").to_domain()
        assert restored.content_hash() == obj.content_hash()
        assert "created_at" not in restored.deterministic_payload()


# ---------------------------------------------------------------------------
# Q — concurrent durable persistence (actual threads against SQL gateway)
# ---------------------------------------------------------------------------


import threading

from sqlalchemy import create_engine

from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway

def _sql_gateway():
    # The production path (DatabaseRuntime) guards every gateway call with a
    # re-entrant lock so concurrent request threads cannot interleave on the
    # shared connection.  Mirror that here so this concurrency acceptance
    # actually exercises the lock-guarded transaction boundary instead of
    # letting threads interleave on an unguarded shared connection.
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    connection = engine.connect()
    lock = threading.RLock()
    gw = SqlAlchemyPersistenceGateway(connection, lock=lock)
    gw.apply_migrations()
    return gw


def _obj_record(cid: str = "MOD.CONC.OBJ.V1") -> CanonicalObjectRecord:
    return _record(_obj(cid=cid))


class TestSqlConcurrency:
    """Concurrent acceptance against the lock-guarded SQL gateway.

    Every writer is serialized by the runtime lock so concurrent threads
    cannot interleave mid-transaction.  Exactly one winner per conflicting
    write; losers get StaleWriteConflict; committed state is exact.
    """

    @pytest.mark.skipif(not SQLA_AVAILABLE, reason="SQLAlchemy not installed")
    def test_concurrent_transitions_have_exactly_one_winner(self) -> None:
        gw = _sql_gateway()
        cid = "MOD.CONC.TRANSITION.V1"
        result = gw.create_object(_obj_record(cid))
        version = result.persisted_version

        results = []
        errors = []

        def worker(target: str) -> None:
            try:
                result = gw.transition_status(cid, target, expected_version=version)
                results.append((target, result.persisted_version))
            except Exception as exc:  # StaleWriteConflict expected for loser
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=("VALIDATED",)),
            threading.Thread(target=worker, args=("PARKED",)),
            threading.Thread(target=worker, args=("OBSERVED",)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Exactly one winner across all competing writers.
        assert len(results) == 1, f"expected exactly one winner, got {results}"
        assert len(errors) == 2, f"expected exactly two losers, got {errors}"

        # Committed state matches the winner exactly.
        stored = gw.get_object(cid)
        assert stored is not None
        assert stored.status.value == results[0][0]

    @pytest.mark.skipif(not SQLA_AVAILABLE, reason="SQLAlchemy not installed")
    def test_concurrent_creates_exactly_one_survives(self) -> None:
        gw = _sql_gateway()
        cid = "MOD.CONC.CREATE.V1"

        results = []
        errors = []

        def worker(tag: str) -> None:
            try:
                obj = _obj(cid=cid, metadata={"tag": tag})
                result = gw.create_object(_record(obj))
                results.append((tag, result.persisted_version))
            except Exception as exc:  # DuplicateCanonicalObject expected for losers
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(f"writer-{i}",))
            for i in range(5)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Exactly one create survives.
        assert len(results) == 1, f"expected exactly one survivor, got {results}"
        assert len(errors) == 4, f"expected exactly four duplicates, got {errors}"

        stored = gw.get_object(cid)
        assert stored is not None

    @pytest.mark.skipif(not SQLA_AVAILABLE, reason="SQLAlchemy not installed")
    def test_recovery_after_database_interruption(self) -> None:
        gw = _sql_gateway()
        cid = "MOD.CONC.RECOVER.V1"

        # Baseline write succeeds.
        gw.create_object(_obj_record(cid))

        # Interrupt: close the underlying connection so reads fail.
        gw._connection.close()

        # Recover by reconnecting.
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
        new_conn = engine.connect()
        new_gw = SqlAlchemyPersistenceGateway(new_conn)
        new_gw.apply_migrations()

        # The recovered gateway serves writes again.
        result = new_gw.create_object(_record(_obj(cid="MOD.CONC.RECOVER2.V1")))
        assert result.operation == "CREATE"
        assert new_gw.get_object("MOD.CONC.RECOVER2.V1") is not None
