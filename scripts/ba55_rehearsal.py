"""BA-55 local private-staging rehearsal (durable PostgreSQL, no containers).

BA-55 §16 rehearsal, executed against a DISPOSABLE local PostgreSQL database:

 1. recreate the disposable database
 2. apply migrations explicitly (never by import or startup)
 3. provision the private operator
 4. start the application with CEREBUS_PROFILE=PRIVATE_STAGING
 5. authenticate and exercise Ask / Markets / Models / Research
 6. publish a governed fixture snapshot through the real materializer
 7. restart the application and read the same persisted snapshot
 8. verify session continuity according to policy
 9. revoke the session, restart again, prove the credential stays invalid
10. back up the database logically, restore it into a second database,
    and verify snapshot / session / corpus-generation integrity
11. report readiness for every dependency

No external service is contacted.  No licensed market data is downloaded.  The
only Docker-equivalent lane (image build) is reported separately as blocked when
a container runtime is unavailable.

Usage:
    py -3 scripts/ba55_rehearsal.py \
        --admin-url postgresql+psycopg2://postgres:REPLACE@127.0.0.1:5432/postgres \
        --evidence-dir implementation/forge/book_v/private_deployment_qualification_1
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB_NAME = "cerebus_ba55_rehearsal"
RESTORE_DB_NAME = "cerebus_ba55_restore"
SNAPSHOT_REFERENCE = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
SNAPSHOT_INSTRUMENT = "XAUUSD"


def _log(message: str) -> None:
    print(f"[ba55] {message}", flush=True)


def _split_url(url: str) -> tuple[str, str]:
    """Split a SQLAlchemy URL into (base without database, database name)."""

    head, _, tail = url.rpartition("/")
    database, _, query = tail.partition("?")
    suffix = f"?{query}" if query else ""
    return head, database + suffix


def _database_url(admin_url: str, name: str) -> str:
    head, _ = _split_url(admin_url)
    return f"{head}/{name}"


def _maintenance_connection(admin_url: str):
    from sqlalchemy import create_engine, text

    engine = create_engine(admin_url, future=True, isolation_level="AUTOCOMMIT")
    return engine, engine.connect()


def recreate_database(admin_url: str, name: str) -> None:
    from sqlalchemy import text

    engine, connection = _maintenance_connection(admin_url)
    try:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        connection.close()
        engine.dispose()


def drop_database(admin_url: str, name: str) -> bool:
    from sqlalchemy import text

    engine, connection = _maintenance_connection(admin_url)
    try:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        return True
    except Exception:
        return False
    finally:
        connection.close()
        engine.dispose()


def apply_migrations(url: str) -> dict:
    result = subprocess.run(
        [sys.executable, "-m", "app.forge.persistence.sql.migrate", "--apply", "--url", url],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": "."},
    )
    return {
        "exit_code": result.returncode,
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
    }


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_application(url: str, port: int, log_path: Path) -> subprocess.Popen:
    env = {
        **os.environ,
        "PYTHONPATH": ".",
        "PYTHONUNBUFFERED": "1",
        "CEREBUS_PROFILE": "PRIVATE_STAGING",
        "CEREBUS_DATABASE_URL": url,
        "FORGE_ENVIRONMENT": "staging",
        "CEREBUS_RATE_LIMIT_PER_MINUTE": "0",
    }
    handle = log_path.open("w", encoding="utf-8")
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(ROOT),
        env=env,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )


def wait_for_readiness(base_url: str, timeout: float = 60.0) -> dict:
    import httpx

    deadline = time.time() + timeout
    last: dict = {"status": "NOT_REACHED"}
    while time.time() < deadline:
        try:
            response = httpx.get(f"{base_url}/forge/v1/application/readiness", timeout=3)
            last = {
                "status_code": response.status_code,
                **response.json(),
            }
            if response.status_code in (200, 503):
                return last
        except Exception as exc:
            last = {"status": "NOT_REACHED", "error": type(exc).__name__}
        time.sleep(0.5)
    return last


def stop_application(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:  # pragma: no cover
        process.kill()


def publish_fixture_snapshot(url: str, *, now: datetime) -> dict:
    """Materialize the canonical gold model through the real pipeline."""

    from sqlalchemy import create_engine

    from app.forge.service.market_feed import FeedMode, build_market_feed
    from app.forge.service.snapshot_persistence import SqlGovernedSnapshotStore

    engine = create_engine(url, future=True)
    connection = engine.connect()
    try:
        store = SqlGovernedSnapshotStore(connection)
        store.verify_ready()
        feed = build_market_feed(
            clock=lambda: now,
            mode=FeedMode.OFFLINE_REPLAY,
            instruments=(SNAPSHOT_INSTRUMENT,),
            snapshots=store,
        )
        feed.ingest_window(
            instrument_id=SNAPSHOT_INSTRUMENT,
            timeframe="M5",
            start=now - timedelta(hours=20),
            end=now,
            limit=300,
        )
        connection.commit()
        snapshot = store.latest(SNAPSHOT_INSTRUMENT)
        if snapshot is None:
            return {"published": False, "reason": "no snapshot materialized"}
        return {
            "published": True,
            "snapshot_id": snapshot.snapshot_id,
            "snapshot_digest": snapshot.snapshot_digest,
            "output_hash": snapshot.output_hash,
            "provenance_class": snapshot.provenance_class,
            "as_of": snapshot.as_of,
            "model_id": snapshot.model_id,
            "model_version": snapshot.model_version,
        }
    finally:
        connection.close()
        engine.dispose()


def prepare_database(url: str) -> str:
    """Create the schema in a fresh target (explicit migration, never a side effect)."""

    from sqlalchemy import create_engine

    from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway

    engine = create_engine(url, future=True)
    connection = engine.connect()
    try:
        gateway = SqlAlchemyPersistenceGateway(connection)
        outcome = gateway.apply_migrations()
        connection.commit()
        return outcome
    finally:
        connection.close()
        engine.dispose()


def dump_database(url: str) -> dict:
    from sqlalchemy import inspect, text
    from sqlalchemy import create_engine

    engine = create_engine(url, future=True)
    connection = engine.connect()
    try:
        inspector = inspect(connection)
        dump: dict[str, list[dict]] = {}
        for table in inspector.get_table_names():
            if table == "forge_schema_migrations":
                # Schema state, not application data: the restore target keeps
                # its own migration ledger created by the explicit migration.
                continue
            rows = connection.execute(text(f'SELECT * FROM "{table}"')).mappings().all()
            dump[table] = [dict(row) for row in rows]
        return dump
    finally:
        connection.close()
        engine.dispose()


def restore_database(url: str, dump: dict) -> dict:
    from sqlalchemy import create_engine, text

    engine = create_engine(url, future=True)
    connection = engine.connect()
    written: dict[str, int] = {}
    try:
        try:
            connection.execute(text("SET session_replication_role = 'replica'"))
        except Exception:  # pragma: no cover - non-superuser fallback
            pass
        for table in sorted(dump):
            rows = dump[table]
            written[table] = 0
            for row in rows:
                columns = list(row)
                placeholders = ", ".join(f":{name}" for name in columns)
                column_list = ", ".join(f'"{name}"' for name in columns)
                connection.execute(
                    text(
                        f'INSERT INTO "{table}" ({column_list}) VALUES ({placeholders})'
                    ),
                    row,
                )
                written[table] += 1
        try:
            connection.execute(text("SET session_replication_role = 'origin'"))
        except Exception:  # pragma: no cover
            pass
        connection.commit()
        return written
    finally:
        connection.close()
        engine.dispose()


def _surface_results(client, headers: dict) -> dict:
    results: dict = {}
    for path in ("/forge/v1/markets", "/forge/v1/models", "/forge/v1/research"):
        response = client.get(path, headers=headers)
        results[path] = {
            "status_code": response.status_code,
            "code": (response.json().get("code") if response.status_code >= 400 else None),
        }
    verify = client.get("/forge/v1/ask/session/verify", headers=headers)
    results["/forge/v1/ask/session/verify"] = {"status_code": verify.status_code}
    ask = client.post(
        "/forge/v1/ask",
        json={"query": "What structural levels are defined by the gold game model on XAUUSD?"},
        headers=headers,
    )
    body = ask.json()
    results["/forge/v1/ask"] = {
        "status_code": ask.status_code,
        "outcome": body.get("outcome"),
        "stage": body.get("stage"),
    }
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BA-55 private-staging rehearsal")
    parser.add_argument(
        "--admin-url",
        default=os.getenv("CEREBUS_ADMIN_DATABASE_URL", ""),
        help="URL of a database the operator may create disposable databases in",
    )
    parser.add_argument(
        "--evidence-dir",
        default="implementation/forge/book_v/private_deployment_qualification_1",
    )
    parser.add_argument(
        "--sqlite-db",
        default="",
        help=(
            "run the portable-schema rehearsal on a disposable SQLite file "
            "instead of PostgreSQL (used when the host PostgreSQL lacks the "
            "pgvector package that migration 003 requires)"
        ),
    )
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument(
        "--keep-database",
        action="store_true",
        help="keep the rehearsal database after the run",
    )
    args = parser.parse_args(argv)

    import httpx

    admin_url = args.admin_url.strip()
    if not admin_url and not args.sqlite_db:
        raise SystemExit(
            "--admin-url (or CEREBUS_ADMIN_DATABASE_URL) is required "
            "unless --sqlite-db selects the portable-schema lane"
        )

    evidence_dir = ROOT / args.evidence_dir
    evidence_dir.mkdir(parents=True, exist_ok=True)
    receipt: dict = {
        "build": "BA-55",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "database": {"name": DB_NAME, "server": _surface_host(admin_url)},
        "steps": [],
    }

    sqlite_path = Path(args.sqlite_db) if args.sqlite_db else None
    if sqlite_path is not None:
        _log(f"recreating the disposable SQLite database at {sqlite_path}")
        for candidate in (sqlite_path, sqlite_path.with_name(RESTORE_DB_NAME + ".db")):
            if candidate.exists():
                candidate.unlink()
        sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{sqlite_path.as_posix()}"
        restore_url = f"sqlite:///{sqlite_path.with_name(RESTORE_DB_NAME + '.db').as_posix()}"
        receipt["database"] = {
            "engine": "sqlite",
            "name": sqlite_path.name,
            "url_shape": f"sqlite:///{sqlite_path.name}",
            "postgresql_lane": "BLOCKED_PGVECTOR_UNAVAILABLE",
            "note": (
                "migration 003 requires the pgvector package; the full "
                "PostgreSQL chain cannot be applied on this host"
            ),
        }
    else:
        _log("recreating the disposable database")
        recreate_database(admin_url, DB_NAME)
        drop_database(admin_url, RESTORE_DB_NAME)
        url = _database_url(admin_url, DB_NAME)
        restore_url = _database_url(admin_url, RESTORE_DB_NAME)
        receipt["database"].update(
            {
                "engine": "postgresql",
                "url_shape": _url_shape(url),
                "pgvector_available": _pgvector_available(admin_url),
            }
        )

    _log("applying migrations explicitly")
    migration = apply_migrations(url)
    receipt["steps"].append({"step": "migrations", **migration})
    if migration["exit_code"] not in (0, 1):
        _write(receipt, evidence_dir, "REHEARSAL_RECEIPT.json")
        return 2

    _log("provisioning the private operator")
    from sqlalchemy import create_engine

    from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway
    from app.forge.service.operator import provision_operator

    engine = create_engine(url, future=True)
    connection = engine.connect()
    gateway = SqlAlchemyPersistenceGateway(connection)
    operator, token = provision_operator(
        gateway, role="RESEARCH_ADMIN", ttl_minutes=120, token_out=None
    )
    connection.commit()
    connection.close()
    engine.dispose()
    receipt["operator"] = operator.receipt() | {"raw_token_stored": False}

    now = SNAPSHOT_REFERENCE
    published = publish_fixture_snapshot(url, now=now)
    receipt["fixture_snapshot"] = published
    if not published.get("published"):
        _write(receipt, evidence_dir, "REHEARSAL_RECEIPT.json")
        return 3

    port = args.port or _free_port()
    base_url = f"http://127.0.0.1:{port}"
    receipt["application"] = {"base_url": base_url, "profile": "PRIVATE_STAGING"}
    log_path = Path(tempfile.mkdtemp(prefix="ba55-")) / "app.log"

    _log(f"starting the application on {base_url}")
    process = start_application(url, port, log_path)
    headers = {"Authorization": f"Bearer {token}"}
    try:
        readiness = wait_for_readiness(base_url)
        receipt["readiness"] = readiness
        if readiness.get("status_code") != 200:
            receipt["steps"].append(
                {"step": "readiness", "outcome": "FAILED", "log_tail": _tail(log_path)}
            )
            _write(receipt, evidence_dir, "REHEARSAL_RECEIPT.json")
            return 4

        with httpx.Client(base_url=base_url, timeout=30) as client:
            receipt["steps"].append(
                {"step": "surfaces", "results": _surface_results(client, headers)}
            )

            snapshot_response = client.get(
                f"/forge/v1/models/{published['model_id']}/snapshot",
                params={
                    "instrument_id": SNAPSHOT_INSTRUMENT,
                    "as_of": "2026-12-08T19:00:00Z",
                },
                headers=headers,
            )
            receipt["steps"].append(
                {
                    "step": "historical_snapshot_lookup",
                    "status_code": snapshot_response.status_code,
                    "resolution": snapshot_response.json().get("resolution"),
                }
            )

            earlier = client.get(
                f"/forge/v1/models/{published['model_id']}/snapshot",
                params={
                    "instrument_id": SNAPSHOT_INSTRUMENT,
                    "as_of": "2026-12-08T12:00:00Z",
                },
                headers=headers,
            )
            receipt["steps"].append(
                {
                    "step": "historical_before_first_snapshot",
                    "status_code": earlier.status_code,
                    "code": earlier.json().get("code"),
                }
            )

            foreign = client.get(
                f"/forge/v1/models/{published['model_id']}/snapshot",
                params={"instrument_id": "SPX", "as_of": "2026-12-08T19:00:00Z"},
                headers=headers,
            )
            receipt["steps"].append(
                {
                    "step": "instrument_without_snapshot",
                    "status_code": foreign.status_code,
                    "code": foreign.json().get("code"),
                }
            )
            unauthorized = client.get("/forge/v1/models")
            receipt["steps"].append(
                {"step": "unauthenticated_models", "status_code": unauthorized.status_code}
            )

        _log("restarting the application (snapshot + session must survive)")
        stop_application(process)
        process = start_application(url, port, log_path)
        readiness_after = wait_for_readiness(base_url)
        receipt["readiness_after_restart"] = readiness_after
        with httpx.Client(base_url=base_url, timeout=30) as client:
            after = client.get(
                f"/forge/v1/models/{published['model_id']}/snapshot",
                params={
                    "instrument_id": SNAPSHOT_INSTRUMENT,
                    "as_of": "2026-12-08T19:00:00Z",
                },
                headers=headers,
            )
            body = after.json()
            receipt["steps"].append(
                {
                    "step": "snapshot_after_restart",
                    "status_code": after.status_code,
                    "same_snapshot_id": body.get("snapshot", {}).get("snapshot_id")
                    == published["snapshot_id"],
                    "same_digest": body.get("snapshot", {}).get("snapshot_digest")
                    == published["snapshot_digest"],
                }
            )
            session_after = client.get("/forge/v1/ask/session/verify", headers=headers)
            receipt["steps"].append(
                {"step": "session_after_restart", "status_code": session_after.status_code}
            )

            _log("revoking the session")
            revoked = client.post("/forge/v1/session/revoke", headers=headers)
            receipt["steps"].append(
                {"step": "session_revoked", "status_code": revoked.status_code}
            )
            receipt["steps"].append(
                {"step": "surfaces_after_revocation", "results": _surface_results(client, headers)}
            )

        _log("restarting again (the revoked credential must stay invalid)")
        stop_application(process)
        process = start_application(url, port, log_path)
        wait_for_readiness(base_url)
        with httpx.Client(base_url=base_url, timeout=30) as client:
            receipt["steps"].append(
                {
                    "step": "surfaces_after_revocation_and_restart",
                    "results": _surface_results(client, headers),
                }
            )
    finally:
        stop_application(process)

    _log("logical backup and restore into a second database")
    dump = dump_database(url)
    if sqlite_path is None:
        recreate_database(admin_url, RESTORE_DB_NAME)
    prepare_database(restore_url)
    written = restore_database(restore_url, dump)

    restored_snapshot = _snapshot_row(restore_url, published["snapshot_id"])
    restored_session = _session_row(restore_url, operator.session_id)
    restored_generation = _generation_row(restore_url)
    backup_receipt = {
        "build": "BA-55",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_database": receipt["database"]["name"],
        "restore_database": RESTORE_DB_NAME,
        "engine": receipt["database"]["engine"],
        "tables": {name: len(rows) for name, rows in sorted(dump.items())},
        "rows_written": written,
        "integrity": {
            "snapshot_id": published["snapshot_id"],
            "snapshot_digest_source": published["snapshot_digest"],
            "snapshot_digest_restored": (restored_snapshot or {}).get("snapshot_digest"),
            "snapshot_digest_matches": (restored_snapshot or {}).get("snapshot_digest")
            == published["snapshot_digest"],
            "session_revoked_at_restored": (restored_session or {}).get("revoked_at")
            is not None,
            "session_id_restored": (restored_session or {}).get("session_id")
            == operator.session_id,
            "corpus_generation_restored": (restored_generation or {}).get("generation_id"),
        },
        "restore_database_dropped": (
            _unlink(Path(sqlite_path.with_name(RESTORE_DB_NAME + ".db")))
            if sqlite_path is not None
            else drop_database(admin_url, RESTORE_DB_NAME)
        ),
        "rehearsal_database_retained": bool(args.keep_database),
    }
    receipt["backup_restore"] = backup_receipt
    receipt["finished_at"] = datetime.now(timezone.utc).isoformat()

    _write(backup_receipt, evidence_dir, "BACKUP_RESTORE_RECEIPT.json")
    _write(receipt, evidence_dir, "REHEARSAL_RECEIPT.json")

    verdicts = _verdicts(receipt)
    receipt["verdicts"] = verdicts
    ok = all(verdicts.values())
    _write(receipt, evidence_dir, "REHEARSAL_RECEIPT.json")
    _log(f"rehearsal complete: integrity={'OK' if ok else 'FAILED'}")
    for name, passed in verdicts.items():
        _log(f"  {'PASS' if passed else 'FAIL'} {name}")
    if not args.keep_database:
        dropped = (
            _unlink(sqlite_path)
            if sqlite_path is not None
            else drop_database(admin_url, DB_NAME)
        )
        _log(f"rehearsal database dropped: {dropped}")
    return 0 if ok else 5


def _by_step(receipt: dict) -> dict[str, dict]:
    steps: dict[str, dict] = {}
    for item in receipt.get("steps", []):
        if isinstance(item, dict) and item.get("step"):
            steps[item["step"]] = item
    return steps


def _all_status(results: dict, expected: int) -> bool:
    return bool(results) and all(
        entry.get("status_code") == expected for entry in results.values()
    )


def _verdicts(receipt: dict) -> dict[str, bool]:
    """Named verifications: evidence, not a single opaque boolean."""

    steps = _by_step(receipt)
    readiness = receipt.get("readiness", {})
    after_readiness = receipt.get("readiness_after_restart", {})
    integrity = receipt.get("backup_restore", {}).get("integrity", {})

    return {
        "migrations_applied_explicitly": steps.get("migrations", {}).get("exit_code")
        in (0, 1)
        and "compatibility_after=OK" in steps.get("migrations", {}).get("stdout", ""),
        "readiness_reports_ready": readiness.get("status_code") == 200
        and readiness.get("status") == "READY",
        "readiness_after_restart_ready": after_readiness.get("status_code") == 200
        and after_readiness.get("status") == "READY",
        "four_surfaces_authenticated": _all_status(
            steps.get("surfaces", {}).get("results", {}), 200
        ),
        "historical_snapshot_resolved": steps.get("historical_snapshot_lookup", {}).get(
            "status_code"
        )
        == 200
        and steps.get("historical_snapshot_lookup", {}).get("resolution") == "FOUND",
        "earlier_cutoff_refused": steps.get("historical_before_first_snapshot", {}).get(
            "code"
        )
        == "HISTORICAL_UNAVAILABLE",
        "absent_instrument_not_substituted": steps.get(
            "instrument_without_snapshot", {}
        ).get("code")
        == "NO_SNAPSHOT_FOR_INSTRUMENT",
        "unauthenticated_request_refused": steps.get("unauthenticated_models", {}).get(
            "status_code"
        )
        == 401,
        "snapshot_survives_restart": bool(
            steps.get("snapshot_after_restart", {}).get("same_snapshot_id")
            and steps.get("snapshot_after_restart", {}).get("same_digest")
        ),
        "session_survives_restart": steps.get("session_after_restart", {}).get(
            "status_code"
        )
        == 200,
        "revocation_closes_all_surfaces": _all_status(
            steps.get("surfaces_after_revocation", {}).get("results", {}), 401
        ),
        "revocation_survives_restart": _all_status(
            steps.get("surfaces_after_revocation_and_restart", {}).get("results", {}),
            401,
        ),
        "backup_restore_preserves_snapshot": integrity.get("snapshot_digest_matches")
        is True,
        "backup_restore_preserves_revocation": integrity.get(
            "session_revoked_at_restored"
        )
        is True,
        "backup_restore_preserves_generation": bool(
            integrity.get("corpus_generation_restored")
        ),
    }


def _unlink(path: Path) -> bool:
    try:
        path.unlink()
        return True
    except OSError:
        return False


def _pgvector_available(admin_url: str) -> bool:
    """Whether the server ships the pgvector package (migration 003 needs it)."""

    from sqlalchemy import create_engine, text

    try:
        engine = create_engine(admin_url, future=True)
        connection = engine.connect()
    except Exception:
        return False
    try:
        row = connection.execute(
            text("SELECT COUNT(*) FROM pg_available_extensions WHERE name = 'vector'")
        ).scalar()
        return bool(row)
    except Exception:
        return False
    finally:
        connection.close()
        engine.dispose()


def _snapshot_row(url: str, snapshot_id: str) -> dict | None:
    from sqlalchemy import create_engine, text

    engine = create_engine(url, future=True)
    connection = engine.connect()
    try:
        row = connection.execute(
            text(
                "SELECT snapshot_id, snapshot_digest FROM forge_model_snapshots"
                " WHERE snapshot_id = :sid"
            ),
            {"sid": snapshot_id},
        ).mappings().first()
        return dict(row) if row else None
    finally:
        connection.close()
        engine.dispose()


def _session_row(url: str, session_id: str) -> dict | None:
    from sqlalchemy import create_engine, text

    engine = create_engine(url, future=True)
    connection = engine.connect()
    try:
        row = connection.execute(
            text(
                "SELECT session_id, revoked_at FROM forge_sessions WHERE session_id = :sid"
            ),
            {"sid": session_id},
        ).mappings().first()
        return dict(row) if row else None
    finally:
        connection.close()
        engine.dispose()


def _generation_row(url: str) -> dict | None:
    from sqlalchemy import create_engine, text

    engine = create_engine(url, future=True)
    connection = engine.connect()
    try:
        row = connection.execute(
            text(
                "SELECT generation_id, mode FROM forge_corpus_generations"
                " WHERE publication_state = 'PUBLISHED' ORDER BY published_at DESC"
            )
        ).mappings().first()
        return dict(row) if row else None
    finally:
        connection.close()
        engine.dispose()


def _write(payload: dict, directory: Path, name: str) -> None:
    path = directory / name
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str), encoding="utf-8")
    _log(f"wrote {path}")


def _tail(path: Path, lines: int = 25) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    except OSError:
        return []


def _surface_host(url: str) -> str:
    try:
        from sqlalchemy.engine import make_url

        parsed = make_url(url)
        return f"{parsed.host}:{parsed.port}/{parsed.database}"
    except Exception:
        return "unknown"


def _url_shape(url: str) -> str:
    try:
        from sqlalchemy.engine import make_url

        parsed = make_url(url)
        # Never echo a password.
        return f"{parsed.drivername}://{parsed.username}@{parsed.host}:{parsed.port}/{parsed.database}"
    except Exception:  # pragma: no cover
        return "unknown"


if __name__ == "__main__":
    raise SystemExit(main())
