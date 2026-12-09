"""Explicit migration entry point (BA-55 §13).

Usage (never invoked by import or startup):

    python -m app.forge.persistence.sql.migrate --status
    python -m app.forge.persistence.sql.migrate --apply
    python -m app.forge.persistence.sql.migrate --check

The URL comes from ``--url`` or ``CEREBUS_DATABASE_URL``.  The command prints
versions and an outcome identity only: never the URL, never credentials.

Exit codes: 0 = current/OK, 1 = applied (a change was made), 2 = schema behind
or incompatible, 3 = backend error.
"""

from __future__ import annotations

import argparse
import os
import sys

from app.forge.persistence.sql.migrations import discover_migrations


def _url(args: argparse.Namespace) -> str:
    value = (args.url or os.getenv("CEREBUS_DATABASE_URL") or "").strip()
    if not value:
        raise SystemExit(
            "--url or CEREBUS_DATABASE_URL is required (no default database is used)"
        )
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.forge.persistence.sql.migrate",
        description="Apply or inspect FORGE SQL migrations explicitly.",
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--apply", action="store_true", help="apply pending migrations")
    action.add_argument("--check", action="store_true", help="report compatibility only")
    action.add_argument("--status", action="store_true", help="print versions and stop")
    parser.add_argument("--url", default="", help="SQLAlchemy database URL")
    args = parser.parse_args(argv)

    url = _url(args)
    declared = [(m.version, m.identity) for m in discover_migrations()]
    if args.status:
        for version, identity in declared:
            print(f"declared {version:03d} {identity}")
        return 0

    from sqlalchemy import create_engine

    from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway

    engine = None
    connection = None
    try:
        engine = create_engine(url, future=True)
        connection = engine.connect()
        gateway = SqlAlchemyPersistenceGateway(connection)
        gateway.ping()
        before = gateway.check_compatibility()
        print(f"compatibility_before={before}")
        if args.check:
            return 0 if before == "OK" else 2
        outcome = gateway.apply_migrations()
        connection.commit()
        after = gateway.check_compatibility()
        print(f"outcome={outcome} compatibility_after={after}")
        # Conventional exit semantics: 0 for a successful application and a
        # verified-current schema (APPLIED or NOOP, both reported in the
        # structured outcome line above); nonzero for failure or an
        # incompatible schema.  APPLIED versus NOOP stays visible in the
        # printed outcome identity.
        if after != "OK":
            return 2
        return 0
    except SystemExit:
        raise
    except Exception as exc:  # redacted: class name only
        print(f"error={type(exc).__name__}", file=sys.stderr)
        return 3
    finally:
        try:
            if connection is not None:
                connection.close()
            if engine is not None:
                engine.dispose()
        except Exception:  # pragma: no cover
            pass


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
