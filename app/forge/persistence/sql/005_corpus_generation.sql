-- FORGE persistence — migration 005_corpus_generation
-- Book V / BA-55 §5: durable publication identity for the canonical corpus.
-- Forward-only, additive, never destructive: 001-004 are untouched.
--
-- A "generation" is the immutable publication record of one compiled corpus:
-- which source artifacts (by path + content digest), which compiled retrieval
-- index hash, and how many records that generation carried. Source rows are
-- keyed by (generation_id, source_path), so a newer generation never
-- overwrites the source evidence of an earlier one: history is preserved.
--
-- Dialect truth: PORTABLE — applies on both PostgreSQL and SQLite (like
-- 001/002/004). No semicolons inside statements (the runner splits on ';').
CREATE TABLE IF NOT EXISTS forge_corpus_generations (
    generation_id     VARCHAR(80)  PRIMARY KEY,
    mode              VARCHAR(40)  NOT NULL,
    manifest_sha256   CHAR(64)     NOT NULL,
    index_hash        VARCHAR(80)  NOT NULL DEFAULT '',
    evidence_count    INTEGER      NOT NULL DEFAULT 0,
    claim_count       INTEGER      NOT NULL DEFAULT 0,
    model_count       INTEGER      NOT NULL DEFAULT 0,
    source_count      INTEGER      NOT NULL DEFAULT 0,
    publication_state VARCHAR(20)  NOT NULL DEFAULT 'PUBLISHED'
        CHECK (publication_state IN ('PUBLISHED', 'SUPERSEDED')),
    published_at      TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS forge_corpus_sources (
    generation_id VARCHAR(80)  NOT NULL,
    source_path   VARCHAR(400) NOT NULL,
    content_digest VARCHAR(80) NOT NULL,
    byte_size     BIGINT       NOT NULL DEFAULT 0,
    PRIMARY KEY (generation_id, source_path),
    FOREIGN KEY (generation_id)
        REFERENCES forge_corpus_generations (generation_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_forge_corpus_sources_digest
    ON forge_corpus_sources (content_digest);

CREATE INDEX IF NOT EXISTS idx_forge_corpus_generations_mode_time
    ON forge_corpus_generations (mode, published_at);
