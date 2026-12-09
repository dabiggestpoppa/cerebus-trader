"""Database runtime owned by the application composition (BA-55 §3).

Ownership rules:

* the engine and its single connection are created by ``connect()`` — never at
  module import;
* the composition calls ``connect()`` explicitly and reports the result;
* migrations are NEVER applied here (explicit operator command only); the
  runtime only *checks* compatibility;
* a lost connection is recoverable: ``recover()`` disposes the dead engine and
  reconnects, so a temporary database interruption is a bounded event;
* a re-entrant lock serializes all access to the single shared connection so
  concurrent HTTP request threads cannot interleave mid-transaction;
* no URL, user or password is ever included in a status payload or a log line.

Concurrency model:

One SQLAlchemy ``Connection`` is owned by the runtime and shared by all
services (authentication, identity, sessions, snapshots, observations,
corpus, audit).  A single connection is not thread-safe for concurrent
``execute()`` calls, so all access is guarded by a re-entrant lock held for
the duration of each gateway call.  This is a serialization mechanism: it
protects the entire transaction boundary (each gateway call is atomic),
at the cost of serializing concurrent database operations.  It is documented
here because it trades throughput for safety.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import RLock
from typing import Any

from sqlalchemy import create_engine, text

from app.forge.persistence.port import MigrationIncompatible, PersistenceUnavailable
from app.forge.persistence.sql.gateway import SqlAlchemyPersistenceGateway
from app.forge.persistence.autocommit import AutoCommitPersistenceGateway
from app.forge.persistence.unavailable import UnavailablePersistenceGateway

__all__ = [
    "DatabaseRuntime",
    "STATUS_NOT_CONNECTED",
    "STATUS_READY",
    "STATUS_UNAVAILABLE",
    "STATUS_SCHEMA_BEHIND",
]

STATUS_NOT_CONNECTED = "NOT_CONNECTED"
STATUS_READY = "READY"
STATUS_UNAVAILABLE = "UNAVAILABLE"
STATUS_SCHEMA_BEHIND = "SCHEMA_BEHIND"


@dataclass
class DatabaseRuntime:
    """One explicitly owned SQLAlchemy engine + connection, lock-guarded.

    The single connection is shared by all persistence clients but every
    access is serialized by ``_lock`` so concurrent request threads cannot
    interleave mid-transaction.
    """

    url: str
    status: str = STATUS_NOT_CONNECTED
    schema: str = "NOT_CHECKED"
    last_error: str = ""
    _engine: Any = field(default=None, repr=False)
    _connection: Any = field(default=None, repr=False)
    _lock: RLock = field(default_factory=RLock, repr=False)

    # -- lifecycle ---------------------------------------------------------

    def connect(self, *, check_schema: bool = True) -> bool:
        """Create the engine and connection, then ping and check the schema."""

        self.close()
        try:
            self._engine = create_engine(self.url, future=True, pool_pre_ping=True)
            self._connection = self._engine.connect()
        except Exception as exc:
            self._engine = None
            self._connection = None
            self.status = STATUS_UNAVAILABLE
            self.last_error = type(exc).__name__
            return False

        self._gateway = SqlAlchemyPersistenceGateway(self._connection, lock=self._lock)
        try:
            self._gateway.ping()
        except Exception as exc:
            self.status = STATUS_UNAVAILABLE
            self.last_error = type(exc).__name__
            return False

        if check_schema:
            try:
                self.schema = self._gateway.check_compatibility()
            except Exception as exc:
                self.schema = "INCOMPATIBLE"
                self.last_error = type(exc).__name__
            if self.schema in {"BEHIND", "INCOMPATIBLE"}:
                self.status = STATUS_SCHEMA_BEHIND
                return False
            if self.schema == "AHEAD":
                # A database newer than the code is a deliberate stop signal.
                self.status = STATUS_SCHEMA_BEHIND
                return False
        self.status = STATUS_READY
        self.last_error = ""
        return True

    def close(self) -> None:
        connection, engine = self._connection, self._engine
        self._connection = None
        self._engine = None
        self._gateway = None
        for resource in (connection, engine):
            if resource is not None:
                try:
                    resource.close() if resource is connection else resource.dispose()
                except Exception:  # pragma: no cover - best effort cleanup
                    pass

    def recover(self) -> bool:
        """Recover from a temporary database interruption."""

        return self.connect()

    # -- connection access -------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._connection is not None

    @property
    def connection(self) -> Any:
        return self._connection

    @property
    def engine(self) -> Any:
        return self._engine

    @property
    def lock(self) -> RLock:
        return self._lock

    # -- access ------------------------------------------------------------

    @property
    def gateway(self) -> Any:
        """The durable port (with the application write boundary), or an
        explicitly unavailable port."""

        if self._gateway is not None and self.status == STATUS_READY:
            return AutoCommitPersistenceGateway(self._gateway)
        return UnavailablePersistenceGateway(
            self.status.lower() or "durable_persistence_unavailable"
        )

    def ping(self) -> bool:
        if self._gateway is None:
            return False
        try:
            self._gateway.ping()
            return True
        except Exception as exc:
            self.status = STATUS_UNAVAILABLE
            self.last_error = type(exc).__name__
            return False

    def apply_migrations(self) -> str:
        """Explicit invocation only — never called by startup."""

        if self._gateway is None:
            raise PersistenceUnavailable("not_connected")
        outcome = self._gateway.apply_migrations()
        # Commit under the lock so concurrent threads cannot interleave.
        if self._lock is not None:
            self._lock.acquire()
        try:
            if self._connection is not None:
                self._connection.commit()
        except Exception as exc:  # pragma: no cover - backend-specific
            raise PersistenceUnavailable(type(exc).__name__) from None
        finally:
            if self._lock is not None:
                self._lock.release()
        self.schema = self._gateway.check_compatibility()
        if self.status != STATUS_READY and self.schema == "OK":
            self.status = STATUS_READY
        return outcome

    def transaction(self) -> Any:
        """Return a transaction context manager over the shared connection.

        The lock is held for the entire transaction block so concurrent
        threads cannot interleave mid-transaction.
        """

        if self._gateway is None:
            raise PersistenceUnavailable("not_connected")
        return self._gateway.transaction()

    # -- status ------------------------------------------------------------

    def status_payload(self) -> dict[str, Any]:
        """Secret-free readiness entry.  Never carries the URL or credentials."""

        return {
            "status": self.status,
            "schema": self.schema,
            "engine": _engine_name(self.url),
            "connected": self.connected,
            "error": self.last_error,
        }


def _engine_name(url: str) -> str:
    prefix = (url or "").split("://", 1)[0]
    return prefix or "none"


__all__.append("MigrationIncompatible")
