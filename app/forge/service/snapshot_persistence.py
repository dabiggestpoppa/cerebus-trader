"""Durable governed snapshot store (BA-55 §6).

Same contract as ``GovernedSnapshotStore`` (``app.forge.service.snapshot_store``)
over the injected SQL connection, so Ask, Markets and Models read one identity
from one durable table.

Properties enforced here:

* full snapshot identity is persisted (instrument, model, version, layer,
  as-of, data cutoff, output hash, snapshot digest, provenance, quality,
  lifecycle);
* published rows are immutable: a duplicate identity with the same digest is a
  no-op, a conflicting identity is rejected;
* retention is reconciled: rows beyond the per-instrument bound become
  ``EXPIRED`` and are never served as current intelligence, while the row is
  kept for audit (history is never rewritten);
* resolution uses the shared decision function, so in-memory and durable
  stores cannot drift;
* a missing table is reported honestly (migration 006 not applied) instead of
  silently degrading to memory.
"""

from __future__ import annotations

import json
from typing import Any

from app.forge.service.model_materialization import ModelSnapshot
from app.forge.service.snapshot_store import (
    DECLARED_PROVENANCE_CLASSES,
    SnapshotIdentityConflict,
    SnapshotResolution,
    SnapshotStoreUnavailable,
    decide_snapshot,
    provenance_class_for,
)

__all__ = ["SqlGovernedSnapshotStore", "SNAPSHOT_TABLE"]

SNAPSHOT_TABLE = "forge_model_snapshots"


def _row_to_snapshot(row: Any) -> ModelSnapshot:
    payload = json.loads(row["payload_json"])
    allowed = set(ModelSnapshot.__dataclass_fields__)
    values = {key: value for key, value in payload.items() if key in allowed}
    for name in ("sub_states", "structural_levels", "explanation_facts"):
        values[name] = tuple(values.get(name) or ())
    for name in ("warnings", "no_go", "evidence_refs", "limitations"):
        values[name] = tuple(values.get(name) or ())
    values.setdefault("seed", None)
    for name in ("directional_state", "setup_eligibility"):
        values[name] = dict(values.get(name) or {})
    return ModelSnapshot(**values)


class SqlGovernedSnapshotStore:
    """Durable snapshot store over one injected SQLAlchemy connection.

    All access is guarded by an optional re-entrant lock so concurrent
    request threads cannot interleave on the shared connection.
    """

    def __init__(
        self,
        connection: Any,
        *,
        max_history: int = 32,
        lock: Any | None = None,
    ) -> None:
        self._connection = connection
        self.max_history = max_history
        self._lock = lock
        self._migrated = False

    # -- schema / infrastructure ------------------------------------------

    def _result(self, statement: str, params: dict[str, Any] | None = None) -> Any:
        from sqlalchemy import text

        if self._lock is not None:
            self._lock.acquire()
        try:
            return self._connection.execute(text(statement), params or {})
        except Exception as exc:  # table missing / backend down
            self._migrated = False
            raise SnapshotStoreUnavailable(
                f"snapshot store unavailable ({type(exc).__name__}); "
                "apply migration 006_model_snapshots"
            ) from None
        finally:
            if self._lock is not None:
                self._lock.release()

    def verify_ready(self) -> None:
        """Fail loudly when the snapshot table is absent."""

        self._result(f"SELECT 1 FROM {SNAPSHOT_TABLE} WHERE 1 = 0")
        self._migrated = True

    def _commit(self) -> None:
        """A published snapshot is durable before it is reported as published."""

        if self._lock is not None:
            self._lock.acquire()
        try:
            if getattr(self._connection, "in_transaction", True):
                self._connection.commit()
        except Exception as exc:
            if self._lock is not None:
                self._lock.release()
            raise SnapshotStoreUnavailable(type(exc).__name__) from None
        finally:
            if self._lock is not None:
                self._lock.release()

    # -- publication -------------------------------------------------------

    def publish(self, snapshot: ModelSnapshot) -> ModelSnapshot:
        existing = self._fetch_one(snapshot.snapshot_id)
        if existing is not None:
            if existing.snapshot_digest != snapshot.snapshot_digest:
                raise SnapshotIdentityConflict(
                    snapshot.snapshot_id,
                    existing.snapshot_digest,
                    snapshot.snapshot_digest,
                )
            return existing

        payload = snapshot.to_dict()
        provenance = provenance_class_for(
            snapshot.source_provenance,
            qualified_live=payload.get("provenance_class") == "QUALIFIED_LIVE",
        )
        if provenance not in DECLARED_PROVENANCE_CLASSES:  # pragma: no cover
            provenance = "SYNTHETIC_FIXTURE"
        try:
            # Raw execute, NOT ``_result``: a primary-key conflict is an
            # idempotency question, not a backend outage.  ``_result`` would
            # mask the driver error as SnapshotStoreUnavailable and hide the
            # concurrent row that the recovery branch below must compare.
            self._insert(
                f"INSERT INTO {SNAPSHOT_TABLE} (snapshot_id, instrument_id,"
                " model_id, model_version, model_runtime_version, layer, as_of,"
                " data_cutoff, output_hash, snapshot_digest, payload_json,"
                " source_provenance, quality, provenance_class,"
                " lifecycle_status, retention_state, persisted_version)"
                " VALUES (:sid, :instrument, :model, :mversion, :runtime,"
                " :layer, :as_of, :cutoff, :ohash, :digest, :payload,"
                " :provenance, :quality, :pclass, 'PUBLISHED', 'RESIDENT', 1)",
                {
                    "sid": snapshot.snapshot_id,
                    "instrument": snapshot.instrument_id,
                    "model": snapshot.model_id,
                    "mversion": snapshot.model_version,
                    "runtime": snapshot.model_runtime_version,
                    "layer": snapshot.layer,
                    "as_of": snapshot.as_of,
                    "cutoff": snapshot.data_cutoff,
                    "ohash": snapshot.output_hash,
                    "digest": snapshot.snapshot_digest,
                    "payload": json.dumps(payload, sort_keys=True),
                    "provenance": snapshot.source_provenance,
                    "quality": snapshot.quality,
                    "pclass": provenance,
                },
            )
        except SnapshotStoreUnavailable:
            raise
        except Exception as exc:  # unique race with a concurrent writer
            concurrent = self._fetch_one(snapshot.snapshot_id)
            if concurrent is not None:
                if concurrent.snapshot_digest != snapshot.snapshot_digest:
                    raise SnapshotIdentityConflict(
                        snapshot.snapshot_id,
                        concurrent.snapshot_digest,
                        snapshot.snapshot_digest,
                    ) from None
                return concurrent
            raise SnapshotStoreUnavailable(type(exc).__name__) from None

        self._enforce_retention(snapshot.instrument_id)
        self._commit()
        return snapshot

    def _insert(self, statement: str, params: dict[str, Any]) -> None:
        """Execute one insert, letting the driver error propagate unmasked."""

        from sqlalchemy import text

        if self._lock is not None:
            self._lock.acquire()
        try:
            self._connection.execute(text(statement), params)
        finally:
            if self._lock is not None:
                self._lock.release()

    def _fetch_one(self, snapshot_id: str) -> ModelSnapshot | None:
        rows = self._result(
            f"SELECT payload_json FROM {SNAPSHOT_TABLE} WHERE snapshot_id = :sid",
            {"sid": snapshot_id},
        ).mappings().fetchall()
        if not rows:
            return None
        return _row_to_snapshot(rows[0])

    def _enforce_retention(self, instrument_id: str) -> None:
        """Mark rows beyond ``max_history`` EXPIRED; never delete audit history."""

        rows = self._result(
            f"SELECT snapshot_id FROM {SNAPSHOT_TABLE}"
            " WHERE instrument_id = :instrument"
            " ORDER BY as_of DESC, snapshot_id DESC",
            {"instrument": instrument_id},
        ).fetchall()
        excess = [row[0] for row in rows[self.max_history:]]
        if not excess:
            return
        for snapshot_id in excess:
            self._result(
                f"UPDATE {SNAPSHOT_TABLE} SET retention_state = 'EXPIRED'"
                " WHERE snapshot_id = :sid",
                {"sid": snapshot_id},
            )

    # -- reads -------------------------------------------------------------

    def _resident_rows(
        self,
        *,
        instrument_id: str | None = None,
        model_id: str | None = None,
        model_version: str | None = None,
        layer: str | None = None,
        snapshot_id: str | None = None,
        include_expired: bool = False,
    ) -> list[ModelSnapshot]:
        clauses: list[str] = []
        params: dict[str, Any] = {}
        if snapshot_id:
            clauses.append("snapshot_id = :sid")
            params["sid"] = snapshot_id
        if instrument_id:
            clauses.append("instrument_id = :instrument")
            params["instrument"] = instrument_id
        if model_id:
            clauses.append("model_id = :model")
            params["model"] = model_id
        if model_version:
            clauses.append("model_version = :model_version")
            params["model_version"] = model_version
        if layer:
            clauses.append("layer = :layer")
            params["layer"] = layer
        if not include_expired:
            clauses.append("retention_state = 'RESIDENT'")
            clauses.append("lifecycle_status = 'PUBLISHED'")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self._result(
            f"SELECT payload_json FROM {SNAPSHOT_TABLE}{where}"
            " ORDER BY as_of ASC, snapshot_id ASC",
            params,
        ).mappings().fetchall()
        return [_row_to_snapshot(row) for row in rows]

    def latest(self, instrument_id: str) -> ModelSnapshot | None:
        rows = self._resident_rows(instrument_id=instrument_id)
        return rows[-1] if rows else None

    def by_id(self, snapshot_id: str) -> ModelSnapshot | None:
        rows = self._resident_rows(snapshot_id=snapshot_id)
        return rows[0] if rows else None

    def history(self, instrument_id: str) -> tuple[ModelSnapshot, ...]:
        return tuple(self._resident_rows(instrument_id=instrument_id))

    def instruments(self) -> tuple[str, ...]:
        rows = self._result(
            f"SELECT DISTINCT instrument_id FROM {SNAPSHOT_TABLE}"
            " WHERE retention_state = 'RESIDENT'"
            " AND lifecycle_status = 'PUBLISHED'"
            " ORDER BY instrument_id"
        ).fetchall()
        return tuple(row[0] for row in rows)

    def resolve(
        self,
        *,
        instrument_id: str | None,
        model_id: str | None = None,
        model_version: str | None = None,
        layer: str | None = None,
        snapshot_id: str | None = None,
        as_of: str | None = None,
        historical: bool = False,
    ) -> SnapshotResolution:
        # Candidates are narrowed by the durable identity columns, then decided
        # by the SAME function the in-memory store uses.
        candidates = self._resident_rows(snapshot_id=snapshot_id) if snapshot_id else (
            self._resident_rows(instrument_id=instrument_id)
        )
        return decide_snapshot(
            candidates,
            instrument_id=instrument_id,
            model_id=model_id,
            model_version=model_version,
            layer=layer,
            snapshot_id=snapshot_id,
            as_of=as_of,
            historical=historical,
        )

    def count(self, *, include_expired: bool = False) -> int:
        clause = "" if include_expired else " WHERE retention_state = 'RESIDENT'"
        row = self._result(f"SELECT COUNT(*) FROM {SNAPSHOT_TABLE}{clause}").first()
        return int(row[0]) if row else 0
