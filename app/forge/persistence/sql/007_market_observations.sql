-- FORGE persistence — migration 007_market_observations
-- Book V / BA-55 §9: durable store for authorized normalized market bars.
-- Forward-only, additive, never destructive.
--
-- One row per (instrument, provider, timeframe, open_time, revision). A repeat
-- ingestion of an identical bar (same source_digest) is a no-op. A DIFFERENT
-- body for the same bar open time is stored as the next revision instead of
-- overwriting the earlier observation, so a silent revision overwrite is not
-- possible.
--
-- provenance_class separates fixture replay from a qualified live source; a
-- fixture observation can never be promoted to QUALIFIED_LIVE by rewriting the
-- row (the store refuses the promotion).
--
-- Dialect truth: PORTABLE — applies on both PostgreSQL and SQLite. Decimal
-- values are stored as text so no dialect-specific numeric handling can round
-- a price.
CREATE TABLE IF NOT EXISTS forge_market_observations (
    observation_id   VARCHAR(200) PRIMARY KEY,
    instrument_id    VARCHAR(40)  NOT NULL,
    provider_id      VARCHAR(64)  NOT NULL,
    timeframe        VARCHAR(16)  NOT NULL,
    open_time        VARCHAR(40)  NOT NULL,
    close_time       VARCHAR(40)  NOT NULL,
    open_price       VARCHAR(32)  NOT NULL,
    high_price       VARCHAR(32)  NOT NULL,
    low_price        VARCHAR(32)  NOT NULL,
    close_price      VARCHAR(32)  NOT NULL,
    volume           VARCHAR(32)  NOT NULL DEFAULT '0',
    finality         VARCHAR(16)  NOT NULL DEFAULT 'FINAL',
    revision         INTEGER      NOT NULL DEFAULT 1,
    provenance_class VARCHAR(30)  NOT NULL
        CHECK (provenance_class IN (
            'FIXTURE_REPLAY', 'SYNTHETIC_FIXTURE', 'QUALIFIED_LIVE'
        )),
    source_identity  VARCHAR(120) NOT NULL DEFAULT '',
    source_digest    CHAR(64)     NOT NULL,
    quality_flags_json TEXT      NOT NULL DEFAULT '[]',
    observed_as_of   VARCHAR(40)  NOT NULL DEFAULT '',
    ingested_at      VARCHAR(40)  NOT NULL,
    UNIQUE (instrument_id, provider_id, timeframe, open_time, revision)
);

CREATE INDEX IF NOT EXISTS idx_forge_market_observations_series
    ON forge_market_observations (instrument_id, timeframe, open_time);

CREATE INDEX IF NOT EXISTS idx_forge_market_observations_provenance
    ON forge_market_observations (provenance_class, ingested_at);
