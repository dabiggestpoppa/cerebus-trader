"""Private operator provisioning CLI (BA-55 §4).

Commands (run from the repository root):

    py -3 scripts/ba55_provision_operator.py provision \
        --email ops@example.invalid --role RESEARCH_ADMIN \
        --ttl-minutes 480 --token-out .secrets/operator.token

    py -3 scripts/ba55_provision_operator.py revoke --session-id <id>
    py -3 scripts/ba55_provision_operator.py revoke-token --token-out .secrets/operator.token
    py -3 scripts/ba55_provision_operator.py revoke-all --user-id <id>
    py -3 scripts/ba55_provision_operator.py status

The database URL comes from --url or CEREBUS_DATABASE_URL.  Migrations must
already be applied (this command only reports schema state; it never migrates).

The raw bearer token is written once to --token-out (owner-only permissions) or,
if no file is given, printed once to stdout with a warning.  Only its SHA-256
digest is stored.  No credential is logged.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway  # noqa: E402
from app.forge.service.operator import (  # noqa: E402
    OperatorProvisionError,
    provision_operator,
    revoke_all_for_user,
    revoke_session_by_token,
)


def _database_url(args: argparse.Namespace) -> str:
    url = (args.url or os.getenv("CEREBUS_DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit("--url or CEREBUS_DATABASE_URL is required")
    return url


def _connect(url: str) -> tuple[object, object]:
    from sqlalchemy import create_engine

    engine = create_engine(url, future=True)
    connection = engine.connect()
    gateway = SqlAlchemyPersistenceGateway(connection)
    try:
        gateway.ping()
        compatibility = gateway.check_compatibility()
    except Exception as exc:  # redacted
        connection.close()
        engine.dispose()
        raise SystemExit(f"database unavailable ({type(exc).__name__})") from None
    if compatibility != "OK":
        connection.close()
        engine.dispose()
        raise SystemExit(
            f"schema is {compatibility}; run: "
            "python -m app.forge.persistence.sql.migrate --apply"
        )
    return engine, connection, gateway  # type: ignore[return-value]


def _cmd_provision(args: argparse.Namespace) -> int:
    url = _database_url(args)
    engine, connection, gateway = _connect(url)  # type: ignore[misc]
    try:
        receipt, token = provision_operator(
            gateway,
            role=args.role,
            email=args.email,
            display_label=args.label,
            ttl_minutes=args.ttl_minutes,
            token_out=args.token_out,
        )
        connection.commit()  # type: ignore[attr-defined]
    except OperatorProvisionError as exc:
        connection.close()  # type: ignore[attr-defined]
        engine.dispose()  # type: ignore[attr-defined]
        print(f"error={exc.code} detail={exc.detail}", file=sys.stderr)
        return 2
    finally:
        try:
            connection.close()  # type: ignore[attr-defined]
            engine.dispose()  # type: ignore[attr-defined]
        except Exception:
            pass

    print(json.dumps(receipt.receipt(), indent=2, sort_keys=True))
    if not receipt.token_file:
        print(
            "\nRAW CREDENTIAL (shown once, store it now, never paste it in a URL):\n"
            f"Bearer {token}",
            file=sys.stdout,
        )
    else:
        print(f"\ncredential written to {receipt.token_file} (owner-only)", file=sys.stderr)
    return 0


def _cmd_revoke_token(args: argparse.Namespace) -> int:
    path = Path(args.token_out)
    token = path.read_text(encoding="utf-8").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    url = _database_url(args)
    engine, connection, gateway = _connect(url)  # type: ignore[misc]
    try:
        session_id = revoke_session_by_token(gateway, token)
        connection.commit()  # type: ignore[attr-defined]
    except OperatorProvisionError as exc:
        print(f"error={exc.code} detail={exc.detail}", file=sys.stderr)
        return 2
    finally:
        connection.close()  # type: ignore[attr-defined]
        engine.dispose()  # type: ignore[attr-defined]
    print(json.dumps({"outcome": "SESSION_REVOKED", "session_id": session_id}))
    return 0


def _cmd_revoke(args: argparse.Namespace) -> int:
    url = _database_url(args)
    engine, connection, gateway = _connect(url)  # type: ignore[misc]
    try:
        gateway.revoke_session(args.session_id)
        connection.commit()  # type: ignore[attr-defined]
    except Exception as exc:
        print(f"error={type(exc).__name__}", file=sys.stderr)
        return 2
    finally:
        connection.close()  # type: ignore[attr-defined]
        engine.dispose()  # type: ignore[attr-defined]
    print(json.dumps({"outcome": "SESSION_REVOKED", "session_id": args.session_id}))
    return 0


def _cmd_revoke_all(args: argparse.Namespace) -> int:
    url = _database_url(args)
    engine, connection, gateway = _connect(url)  # type: ignore[misc]
    try:
        count = revoke_all_for_user(gateway, args.user_id)
        connection.commit()  # type: ignore[attr-defined]
    except OperatorProvisionError as exc:
        print(f"error={exc.code} detail={exc.detail}", file=sys.stderr)
        return 2
    finally:
        connection.close()  # type: ignore[attr-defined]
        engine.dispose()  # type: ignore[attr-defined]
    print(json.dumps({"outcome": "SESSIONS_REVOKED", "count": count}))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    url = _database_url(args)
    engine, connection, gateway = _connect(url)  # type: ignore[misc]
    try:
        compatibility = gateway.check_compatibility()
        users = connection.exec_driver_sql(  # type: ignore[attr-defined]
            "SELECT COUNT(*) FROM forge_users"
        ).scalar()
        sessions = connection.exec_driver_sql(  # type: ignore[attr-defined]
            "SELECT COUNT(*) FROM forge_sessions"
        ).scalar()
        active = connection.exec_driver_sql(  # type: ignore[attr-defined]
            "SELECT COUNT(*) FROM forge_sessions WHERE revoked_at IS NULL"
        ).scalar()
    finally:
        connection.close()  # type: ignore[attr-defined]
        engine.dispose()  # type: ignore[attr-defined]
    print(
        json.dumps(
            {
                "schema": compatibility,
                "operators": users,
                "sessions": sessions,
                "active_sessions": active,
            },
            indent=2,
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CEREBUS private operator administration")
    parser.add_argument("--url", default="", help="database URL (or CEREBUS_DATABASE_URL)")
    sub = parser.add_subparsers(dest="command", required=True)

    provision = sub.add_parser("provision", help="create one operator and one bounded session")
    provision.add_argument("--email", default=None)
    provision.add_argument("--role", default="RESEARCH_ADMIN")
    provision.add_argument("--label", default="Private operator")
    provision.add_argument("--ttl-minutes", type=int, default=480)
    provision.add_argument("--token-out", default=None)
    provision.set_defaults(func=_cmd_provision)

    revoke = sub.add_parser("revoke", help="revoke one session by id")
    revoke.add_argument("--session-id", required=True)
    revoke.set_defaults(func=_cmd_revoke)

    revoke_token = sub.add_parser("revoke-token", help="revoke the session that owns a token file")
    revoke_token.add_argument("--token-out", required=True)
    revoke_token.set_defaults(func=_cmd_revoke_token)

    revoke_all = sub.add_parser("revoke-all", help="revoke every session of one operator")
    revoke_all.add_argument("--user-id", required=True)
    revoke_all.set_defaults(func=_cmd_revoke_all)

    status = sub.add_parser("status", help="report schema and identity counts")
    status.set_defaults(func=_cmd_status)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
