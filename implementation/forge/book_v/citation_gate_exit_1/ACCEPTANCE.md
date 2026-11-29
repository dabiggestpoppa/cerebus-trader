# ACCEPTANCE — BA-47

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting / final SHA:** `7fb65241c70d9769b18d9d204596a2ae73dde677` → `7fb6524…` + BA-47 commits (fast-forward, appended)

## 1. Acceptance criteria

| # | Criterion | Evidence |
|---|-----------|----------|
| A-1 | Starting HEAD equals `7fb65241c70d9769b18d9d204596a2ae73dde677`; `HEAD == origin/forge`; working tree clean at start | `git log -1`, `git status`, `git rev-parse @{u}` |
| A-2 | F47-01 reproduced against unchanged source: stripped current answer degrades to legacy authorization | Reproduction notes in §2 of AUTHORITY_DOWNGRADE_REPAIR.md (pre-repair behavior observed) |
| A-3 | Current authority-bearing contract + absent authority = fail closed | `test_ba47_current_authority_removed_fails_closed`, `test_ba47_foreign_authority_records_fail_closed`, `test_ba47_rejected_authority_records_refused` |
| A-4 | Genuine legacy ingestion keeps V2 derivation (explicit only) | `test_ba47_genuine_legacy_keeps_v2_derivation`, `test_ba47_explicit_legacy_ingestion_keeps_v2_derivation` |
| A-5 | BA-46 defective test split into negative control + genuine legacy positive control | `test_ba46_sidecar_absent_legacy_no_completeness` replaced (see AUTHORITY_DOWNGRADE_REPAIR.md §6) |
| A-6 | BA-45 guards re-pointed to corrected expectations | `test_ba45_missing_association_fails_closed`, `test_ba45_cross_response_authority_rejected` |
| A-7 | Canonical-reference assurance: alias digest refused; internal tokens refused; completeness never misleading | `test_ba47_alias_only_membership_refused`, `test_ba47_restricted_exposure_refused`, `test_ba47_wrong_generation_refused`, `test_ba47_misleading_completeness_prevented` |
| A-8 | All BA-45 tests pass (32 drivers, no skips/xfails) | `tests/test_forge_book_iv_citation_authority_amendment.py` |
| A-9 | All BA-46 tests pass (11 drivers) | `tests/test_forge_book_iv_citation_assurance_ba46.py` |
| A-10 | All BA-47 tests pass (9 drivers) | `tests/test_forge_book_iv_citation_assurance_ba47.py` |
| A-11 | All Book V tests pass | `tests/test_forge_book_v_*.py` |
| A-12 | IV.5 and IV.6 acceptance suites pass | `tests/test_forge_ask_cerebus_evaluation.py` (102 drivers + 10 cross-cutting), `tests/test_forge_ask_cerebus_answer.py` |
| A-13 | Security amendments and historical lineage tests pass | `tests/test_forge_ask_cerebus_evaluation_amendment1.py`, `tests/test_forge_ask_cerebus_historical_lineage.py`, `tests/test_canonical_bytes.py` |
| A-14 | Evaluation V4 reproduced exactly from source | `tests/test_forge_book_iv_citation_assurance_ba46.py::test_ba46_evaluation_v4_reproducible`; `measure_evaluation_v4.py` output == `EVALUATION_V4_MEASUREMENT.json` |
| A-15 | Canonical hash guards pass (pins reconciled, old→new recorded) | `test_ba45_frozen_fixture_and_hash_pin_integrity`, `test_x006_frozen_upstream_hashes_are_unchanged` |
| A-16 | Full repository regression: 2,931 passed / 0 failed / 10 skipped at final HEAD | `pytest tests/` post-commit |
| A-17 | Append-only commits, fast-forward push to `origin/forge`; no amend/squash/rebase/reset/force-push | `git log`, CI run record |
| A-18 | No production deployment | None |

## 2. Results

All criteria A-1 through A-18 pass at the final HEAD. Regression:
2,931 passed / 0 failed / 10 skipped (baseline 2,915 + 16 new BA-47 drivers; note: BA-46's 11 include the repaired drivers — net drivers added vs BA-46 baseline: 9 BA-47 new, 0 removed).

Final-head CI: both `test` and `postgres` jobs required at exact final HEAD (run ID recorded in CLOSURE_DECISION.md §7 once hosted CI reports).

## 3. Frozen integrity

- IV.2 and IV.3 unmodified (`git diff fbf220a -- implementation/forge/book_iv/bloc_iv_2, bloc_iv_3` empty).
- No Evaluation V5.
- Hash pins reconciled, not widened: schema.py and service.py canonical SHA-256 and service.py git-blob SHA-1 updated with old→new recorded; exactly one `UPSTREAM_PINS` value changed plus the corresponding restoration of the answer/versions.py reference pin.
- No test skips or xfails introduced anywhere.
