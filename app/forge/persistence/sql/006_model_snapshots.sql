-- FORGE persistence — migration 006_model_snapshots
-- Book V / BA-55 §6: durable governed model snapshots.
-- Forward-only, additive, never destructive.
--
-- Identity is snapshot_id (model_id@version:output_hash-prefix). The row keeps
-- the FULL governed identity of the materialized output, so a historical
-- question resolves by instrument/model/version/layer/cutoff instead of
-- falling back to "the latest snapshot".
--
-- published rows are immutable: a repeat submission of the same identity with
-- the same snapshot_digest is a no-op; the same identity with different
-- content is rejected by the store (never silently overwritten).
--
-- provenance_class separates a fixture/synthetic replay observation from a
-- qualified live observation. retention_state records whether the row is
-- still RESIDENT under the store's retention policy (EXPIRED rows stay for
-- audit but are never served as current intelligence).
--
-- Dialect truth: PORTABLE — applies on both PostgreSQL and SQLite.
CREATE TABLE IF NOT EXISTS forge_model_snapshots (
    snapshot_id           VARCHAR(160) PRIMARY KEY,
    instrument_id         VARCHAR(40)  NOT NULL,
    model_id              VARCHAR(120) NOT NULL,
    model_version         VARCHAR(40)  NOT NULL,
    model_runtime_version VARCHAR(40)  NOT NULL DEFAULT '',
    layer                 VARCHAR(20)  NOT NULL DEFAULT '',
    as_of                 VARCHAR(40)  NOT NULL,
    data_cutoff           VARCHAR(40)  NOT NULL DEFAULT '',
    output_hash           VARCHAR(80)  NOT NULL,
    snapshot_digest       VARCHAR(80)  NOT NULL,
    payload_json          TEXT         NOT NULL,
    source_provenance     VARCHAR(200) NOT NULL DEFAULT '',
    quality               VARCHAR(40)  NOT NULL DEFAULT 'UNKNOWN',
    provenance_class      VARCHAR(30)  NOT NULL DEFAULT 'SYNTHETIC_FIXTURE'
        CHECK (provenance_class IN (
            'FIXTURE_REPLAY', 'SYNTHETIC_FIXTURE', 'QUALIFIED_LIVE'
        )),
    lifecycle_status      VARCHAR(30)  NOT NULL DEFAULT 'PUBLISHED'
        CHECK (lifecycle_status IN ('PUBLISHED', 'WITHDRAWN')),
    retention_state       VARCHAR(20)  NOT NULL DEFAULT 'RESIDENT'
        CHECK (retention_state IN ('RESIDENT', 'EXPIRED')),
    persisted_version     BIGINT       NOT NULL DEFAULT 1,
    published_at          TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_forge_model_snapshots_instrument_time
    ON forge_model_snapshots (instrument_id, as_of);

CREATE INDEX IF NOT EXISTS idx_forge_model_snapshots_model
    ON forge_model_snapshots (model_id, model_version, as_of);

CREATE INDEX IF NOT EXISTS idx_forge_model_snapshots_digest
    ON forge_model_snapshots (snapshot_digest);
