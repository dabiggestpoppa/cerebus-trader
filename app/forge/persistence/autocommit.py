"""Durable-write boundary for the application composition (BA-55 §3).

The SQL gateway deliberately does not commit: callers own transaction
boundaries (a whole canonical batch commits as one unit).  An HTTP application
therefore needs exactly one explicit boundary at which a completed governed
write becomes durable.

This decorator provides that boundary and nothing more:

* a successful WRITE call commits, unless the caller opened an explicit
  ``transaction()`` (that transaction still owns its commit/rollback);
* reads never commit;
* a failed commit surfaces as ``PersistenceUnavailable`` — the caller must not
  report success for a write that did not become durable.

The port is unchanged: this wraps an implementation, it does not replace one.
"""

from __future__ import annotations

from typing import Any

from app.forge.persistence.port import PersistenceError, PersistenceUnavailable

__all__ = ["AutoCommitPersistenceGateway", "WRITE_METHODS"]

#: Mutating port methods.  A completed call commits one durable unit.
WRITE_METHODS: frozenset[str] = frozenset(
    {
        "create_object",
        "transition_status",
        "create_artifact",
        "transition_artifact_state",
        "add_provenance_edge",
        "create_user",
        "transition_user_state",
        "create_identity_link",
        "delete_identity_link",
        "create_session",
        "revoke_session",
        "revoke_all_sessions",
        "put_vector_projection",
        "delete_vector_projection",
        "rebuild_vector_projection",
    }
)


class AutoCommitPersistenceGateway:
    """Wrap a durable gateway so every completed write is committed."""

    def __init__(self, inner: Any) -> None:
        object.__setattr__(self, "_inner", inner)

    # -- boundary ----------------------------------------------------------

    def _commit(self) -> None:
        connection = getattr(self._inner, "_connection", None)
        if connection is None:  # pragma: no cover - non-SQL implementation
            return
        try:
            connection.commit()
        except Exception as exc:
            raise PersistenceUnavailable(type(exc).__name__) from None

    def _deferring(self) -> bool:
        return bool(getattr(self._inner, "_in_transaction", False))

    # -- delegation --------------------------------------------------------

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._inner, name)
        if not callable(attribute):
            return attribute

        def _call(*args: Any, **kwargs: Any) -> Any:
            result = attribute(*args, **kwargs)
            if name in WRITE_METHODS and not self._deferring():
                self._commit()
            return result

        return _call

    # -- explicit passthroughs --------------------------------------------

    def transaction(self) -> Any:
        return self._inner.transaction()

    def ping(self) -> None:
        self._inner.ping()

    def apply_migrations(self) -> str:
        outcome = self._inner.apply_migrations()
        self._commit()
        return outcome

    def check_compatibility(self) -> str:
        return self._inner.check_compatibility()

    def __repr__(self) -> str:  # pragma: no cover - diagnostics only
        return f"AutoCommitPersistenceGateway({type(self._inner).__name__})"


# Keep the import used so a failed subclass check cannot drift silently.
assert issubclass(PersistenceUnavailable, PersistenceError)
