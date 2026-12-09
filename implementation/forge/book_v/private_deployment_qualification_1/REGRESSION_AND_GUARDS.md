# Regression and frozen guards

## Result

```
3196 passed / 34 skipped / 0 failed        in 67.66 s
```

Baseline at the required starting HEAD: 3,153 passed / 34 skipped / 0 failed.
The growth is the 43 new acceptance tests in
`tests/test_forge_private_staging_durability.py`. Nothing else was added, removed
or skipped.

```
tests/test_forge_private_staging_durability.py   43 passed
```

## What the new tests cover

Portable schema and migration discipline, the application runtime's
`BEHIND → APPLIED → READY` path, the write boundary and its durability, durable
identity and revocation, bounded session lifetime, snapshot publish and
resolution codes, historical refusal, instrument derivation and the absence of a
fallback, the two admissibility axes, corpus-generation persistence and
idempotence, observation ingestion with dedup, revision and provenance guards,
operating-profile refusals, security controls, and the readiness report.

## Frozen guards

The repository carries frozen guards that pin an exact set — routes, migrations,
upstream file hashes. BA-55 legitimately adds three migrations, three routes and a
set of new modules, so those exact sets were **amended**, never loosened:

| Guard | Amendment |
|---|---|
| `test_forge_policy.py`, `test_forge_qa.py`, `test_forge_retrieval.py` | migration list `[1..7]`; the three additive routes added to the exact forge route set |
| `test_forge_identity.py`, `test_forge_persistence.py` | `/forge/v1/application/readiness`, `/application/profile`, `/session/revoke` added to the exact set |
| `test_forge_audit_ledger.py` | four new tables added; the migration identities 005–007 asserted |
| `test_forge_book_iii_integration.py`, `test_forge_intelligence_api.py`, `test_forge_market_data.py`, `test_forge_measurements.py`, `test_forge_model_runtime.py`, `test_forge_setup_engine.py`, `test_forge_state_engine.py`, `test_forge_vector_projection.py` | exact SQL file list extended to `001`–`007`; the "no further migration" pin now checks `008` |
| `test_forge_book_v_runtime_citation_authority.py`, `test_forge_market_data_provider_compatibility.py` | allow-list extended with the BA-55 authorized paths, each with the authorizing reason |
| `test_forge_market_data_provider_integration.py` | exact migration prefix list extended to `001`–`007` |
| `test_forge_ask_cerebus_answer.py`, `_context.py`, `_gateway.py` | migration list `[1..7]` |
| `test_forge_ask_cerebus_evaluation.py` | manifest `migration_versions` `(1..7)` |
| `app/forge/ask_cerebus/evaluation/versions.py` | `MIGRATION_VERSIONS = (1..7)`, the pin reconciled rather than dropped |

Every amended assertion still demands an exact set. A fourth unknown migration, an
extra SQL file, or an unlisted route still fails. No assertion was deleted,
weakened to a subset, skipped or marked expected-failure.

The one file amended in application code for a guard is
`app/forge/ask_cerebus/evaluation/versions.py`: its `MIGRATION_VERSIONS` tuple is
the source of the manifest and of `regression.check_migrations()`, so it had to
move with the authorized set. Its ten upstream hashes are unchanged.

## Baseline honesty

The regression figure is from this machine, this session, on this worktree. No
hosted CI result exists for the final SHA: the CI host was unreachable. The
starting HEAD's CI result is not claimed either.
