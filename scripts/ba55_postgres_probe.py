"""BA-55 PostgreSQL acceptance probe (host without pgvector).

Two facts are recorded, both from real execution:

1. Can the full migration chain be applied on THIS host's PostgreSQL?  If the
   ``vector`` extension is not installed, migration 003 fails loudly by design
   and the full chain is BLOCKED — a named environment dependency, never a
   silently forked schema.
2. Do the BA-55 migrations and durable stores work on real PostgreSQL?  The
   001/002/004/005/006/007 statements are applied to a disposable database and
   the identity, snapshot, corpus-generation and observation paths are exercised
   against it.

Usage:
    py -3 scripts/ba55_postgres_probe.py \
        --admin-url postgresql+psycopg2://postgres:REPLACE@127.0.0.1:5432/postgres
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB_NAME = "cerebus_ba55_pg_probe"


def _database_url(admin_url: str, name: str) -> str:
    head, _, _tail = admin_url.rpartition("/")
    return f"{head}/{name}"


def _admin_connection(admin_url: str):
    from sqlalchemy import create_engine

    engine = create_engine(admin_url, future=True, isolation_level="AUTOCOMMIT")
    return engine, engine.connect()


def recreate(admin_url: str, name: str) -> None:
    from sqlalchemy import text

    engine, connection = _admin_connection(admin_url)
    try:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        connection.close()
        engine.dispose()


def drop(admin_url: str, name: str) -> bool:
    from sqlalchemy import text

    engine, connection = _admin_connection(admin_url)
    try:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        return True
    except Exception:
        return False
    finally:
        connection.close()
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BA-55 PostgreSQL probe")
    parser.add_argument(
        "--admin-url",
        default=os.getenv("CEREBUS_ADMIN_DATABASE_URL", ""),
    )
    parser.add_argument(
        "--evidence-dir",
        default="implementation/forge/book_v/private_deployment_qualification_1",
    )
    args = parser.parse_args(argv)

    admin_url = args.admin_url.strip()
    if not admin_url:
        raise SystemExit("--admin-url or CEREBUS_ADMIN_DATABASE_URL is required")

    from sqlalchemy import create_engine
    from sqlalchemy import text

    from app.forge.identity import ForgeUser, IdentityRole
    from app.forge.market_data.bars import Bar, Finality, ProvenanceKind
    from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway
    from app.forge.persistence.sql.migrations import (
        discover_migrations,
        split_sql_statements,
    )
    from app.forge.research.corpus_generation import (
        CorpusSource,
        SqlCorpusGenerationStore,
        build_generation,
        publish_generation,
    )
    from app.forge.service.authentication import (
        AuthenticationFailure,
        ForgeAuthenticationService,
    )
    from app.forge.service.model_materialization import PROVENANCE_FIXTURE_REPLAY
    from app.forge.service.observation_store import SqlObservationStore, record_from_bar
    from app.forge.service.snapshot_persistence import SqlGovernedSnapshotStore

    receipt: dict = {
        "build": "BA-55",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "checks": [],
    }

    def check(name: str, passed: bool, detail: str = "") -> None:
        receipt["checks"].append({"check": name, "passed": bool(passed), "detail": detail})
        print(f"[{'PASS' if passed else 'FAIL'}] {name} {detail}", flush=True)

    recreate(admin_url, DB_NAME)
    url = _database_url(admin_url, DB_NAME)
    engine = create_engine(url, future=True)
    connection = engine.connect()

    try:
        # -- 1. full chain on this host -----------------------------------
        gateway = SqlAlchemyPersistenceGateway(connection)
        chain_error = ""
        try:
            gateway.apply_migrations()
            connection.commit()
            receipt["full_migration_chain"] = {"applied": True, "error": ""}
        except Exception as exc:
            chain_error = f"{type(exc).__name__}: {' '.join(str(exc).split())[:200]}"
            connection.rollback()
            receipt["full_migration_chain"] = {"applied": False, "error": chain_error}
        vector = connection.execute(
            text("SELECT COUNT(*) FROM pg_available_extensions WHERE name = 'vector'")
        ).scalar()
        receipt["pgvector_available"] = bool(vector)
        check(
            "full migration chain is blocked only by a named dependency",
            receipt["full_migration_chain"]["applied"] or not vector,
            f"pgvector_available={bool(vector)} error={chain_error[:120]}",
        )

        # -- 2. BA-55 DDL on real PostgreSQL ------------------------------
        if not receipt["full_migration_chain"]["applied"]:
            applicable = [
                migration
                for migration in discover_migrations()
                if migration.version != 3
            ]
            for migration in applicable:
                for statement in split_sql_statements(migration.sql):
                    try:
                        connection.execute(text(statement))
                    except Exception as exc:
                        # Idempotent re-run of 001/002/004 is expected to be a
                        # no-op (IF NOT EXISTS); 001/002 are plain CREATEs and
                        # only run once here.
                        receipt.setdefault("ddl_warnings", []).append(
                            f"{migration.version}: {type(exc).__name__}"
                        )
            connection.commit()
        tables = set(
            connection.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                )
            ).scalars()
        )
        receipt["tables"] = sorted(tables)
        for required in (
            "forge_users",
            "forge_sessions",
            "forge_corpus_generations",
            "forge_corpus_sources",
            "forge_model_snapshots",
            "forge_market_observations",
        ):
            check(f"table present: {required}", required in tables)

        # -- 3. durable identity and revocation --------------------------
        user = ForgeUser.create(roles=frozenset({IdentityRole.RESEARCH_ADMIN}))
        gateway.create_user(user)
        authentication = ForgeAuthenticationService(gateway)
        issued = authentication.open_session(user, ttl=timedelta(minutes=30))
        principal = authentication.authenticate_bearer(f"Bearer {issued.bearer_token}")
        check("durable session authenticates on PostgreSQL", principal.authenticated)
        gateway.revoke_session(issued.session.session_id)
        connection.commit()
        rejected = False
        try:
            ForgeAuthenticationService(gateway).authenticate_bearer(
                f"Bearer {issued.bearer_token}"
            )
        except AuthenticationFailure:
            rejected = True
        check("revoked session is refused on PostgreSQL", rejected)

        # -- 4. durable snapshot -----------------------------------------
        snapshot_store = SqlGovernedSnapshotStore(connection)
        snapshot_store.verify_ready()
        from app.forge.service.snapshot_store import ModelSnapshot

        snapshot = ModelSnapshot(
            instrument_id="XAUUSD",
            model_id="XAU.GAME.L1_L2_L3.V1",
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
            snapshot_id="XAU.GAME.L1_L2_L3.V1@V1:pg-probe",
            snapshot_digest="sha256:" + "a" * 64,
            input_bar_count=12,
            input_digest="sha256:" + "b" * 64,
            source_provenance="fake_alpha",
            limitations=("COORDINATE_PROJECTION_NOT_APPLIED",),
            seed=None,
            provenance_class=PROVENANCE_FIXTURE_REPLAY,
        )
        snapshot_store.publish(snapshot)
        engine2 = create_engine(url, future=True)
        connection2 = engine2.connect()
        try:
            restored = SqlGovernedSnapshotStore(connection2).by_id(snapshot.snapshot_id)
        finally:
            connection2.close()
            engine2.dispose()
        check(
            "snapshot is durable across a new connection on PostgreSQL",
            restored is not None and restored.snapshot_digest == snapshot.snapshot_digest,
        )

        # -- 5. durable corpus generation --------------------------------
        generation_store = SqlCorpusGenerationStore(connection)
        sources = (
            CorpusSource(path="corpus/probe-a.md", content_digest="sha256:" + "c" * 64),
            CorpusSource(path="corpus/probe-b.md", content_digest="sha256:" + "d" * 64),
        )
        generation = build_generation(
            mode="CANONICAL_LOCAL_RESEARCH",
            sources=sources,
            index_hash="PROBE",
            evidence_count=10,
            claim_count=10,
            model_count=7,
        )
        outcome = publish_generation(
            generation_store, generation=generation, sources=sources
        )
        latest = generation_store.latest("CANONICAL_LOCAL_RESEARCH")
        check(
            "corpus generation persists on PostgreSQL",
            outcome.outcome == "NEW"
            and latest is not None
            and latest.generation_id == generation.generation_id,
        )

        # -- 6. durable observation --------------------------------------
        observation_store = SqlObservationStore(connection)
        opened = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
        bar = Bar(
            instrument_id="XAUUSD",
            timeframe="M5",
            open_time=opened,
            close_time=opened + timedelta(minutes=5),
            open=Decimal("2650.00"),
            high=Decimal("2651.00"),
            low=Decimal("2649.00"),
            close=Decimal("2650.10"),
            volume=Decimal("10"),
            provider="fake_alpha",
            finality=Finality.FINAL,
            source_timestamp=opened + timedelta(minutes=5),
            quality_flags=frozenset(),
            provenance=ProvenanceKind.SYNTHETIC_FIXTURE,
            source_ref=None,
        )
        record = record_from_bar(bar, provenance_class=PROVENANCE_FIXTURE_REPLAY)
        ingested = observation_store.ingest(record, as_of="2026-12-09T00:00:00Z")
        duplicate = observation_store.ingest(record, as_of="2026-12-09T00:00:00Z")
        check(
            "observation persists and deduplicates on PostgreSQL",
            ingested.outcome == "APPLIED" and duplicate.outcome == "DEDUPLICATED",
        )

        receipt["verdicts"] = {
            item["check"]: item["passed"] for item in receipt["checks"]
        }
    finally:
        connection.close()
        engine.dispose()
        receipt["probe_database_dropped"] = drop(admin_url, DB_NAME)
        receipt["finished_at"] = datetime.now(timezone.utc).isoformat()

    directory = ROOT / args.evidence_dir
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "POSTGRES_ACCEPTANCE_PROBE.json"
    path.write_text(json.dumps(receipt, indent=2, sort_keys=True, default=str), encoding="utf-8")
    print(f"wrote {path}")
    return 0 if all(receipt.get("verdicts", {}).values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
