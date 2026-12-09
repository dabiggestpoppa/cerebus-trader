"""A persistence port that is deliberately unavailable (BA-55 §3).

When a private profile requires durable persistence and the database cannot be
reached, the application must NOT quietly fall back to an in-memory gateway.
This port fails every operation with a bounded ``PersistenceUnavailable`` so
authentication refuses (no session can be created or resolved), readiness
reports the dependency as unavailable, and nothing durable is silently faked.
"""

from __future__ import annotations

from typing import Any

from app.forge.persistence.port import PersistenceUnavailable

__all__ = ["UnavailablePersistenceGateway"]


class UnavailablePersistenceGateway:
    """Every read and write fails; nothing is stored in memory instead."""

    def __init__(self, reason: str = "durable_persistence_unavailable") -> None:
        object.__setattr__(self, "reason", reason)

    def _fail(self, *_args: Any, **_kwargs: Any) -> Any:
        raise PersistenceUnavailable(self.reason)

    def __getattr__(self, name: str) -> Any:
        # Structural port compliance (PersistenceGateway is a runtime_checkable
        # Protocol) without pretending any operation can succeed.
        if name.startswith("__"):
            raise AttributeError(name)
        return self._fail

    # -- explicit implementations for the port's infrastructure surface ----

    def ping(self) -> None:
        raise PersistenceUnavailable(self.reason)

    def apply_migrations(self) -> str:
        raise PersistenceUnavailable(self.reason)

    def check_compatibility(self) -> str:
        return "UNAVAILABLE"
