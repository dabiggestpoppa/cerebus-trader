# RATIFICATION_SUPPLEMENT_V1.md

**BA-42 — Book V Citation Surface — Ratification Supplement V1**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `8cd0a204c1c592898836f327d7e7b0d52e0311f4`
**Supplements:** BA-41 `GOVERNANCE_DECISION.md` (OPTION B recommendation),
BA-41 `ACCEPTANCE.md` (25-requirement inventory), BA-41
`CITATION_CONTRACT_AUDIT.md` (field inventory), BA-41
`DEPENDENCY_HANDOFF.md` (dependency handoff).

## 1. Ratification Record

The product owner (EV-GATE-02 owner: Product/UX) has ratified OPTION B —
Expanded Evidence Card — as the Book V citation-presentation design. The
decision is recorded in PRODUCT_OWNER_RATIFICATION_V1.md.

This supplement does **not** close EV-GATE-02. EV-GATE-02 closes only when
all closure evidence passes (PRODUCT_OWNER_RATIFICATION_V1.md §6).

## 2. Approved Depth Fields (OPTION B)

| Field | BEGINNER | OPERATOR | RESEARCHER |
|-------|----------|----------|------------|
| `source_ref_id` | ✅ | ✅ | ✅ |
| `generation` | ✅ | ✅ | ✅ |
| `source_ref_type` | ❌ | ✅ | ✅ |
| `source_status` | ❌ | ✅ | ✅ |
| `provenance_refs` | ❌ | ❌ | ✅ (filtered) |
| `evidence_refs` | ❌ | ❌ | ✅ (filtered) |

`provenance_refs` and `evidence_refs` elements are filtered per-element
through `is_internal_ref()` at the Book V adapter. Internal-reference
elements are excluded from the rendered surface.

## 3. Requirement Inventory (Updated from BA-41)

| ID | Class | Requirement | Status | Gate Dependency |
|----|-------|-------------|--------|-----------------|
| BV-F1-01 | F1 | Render ValidatedAnswer sections/claims/citations | Implemented (BA-38/40) | — |
| BV-F1-04 | F1 | Preserve model generation in citations | Implemented (BA-38/40) | — |
| BV-F1-09 | F1 | Preserve limitations as inherited restrictions | Implemented (BA-38/40) | — |
| BV-F1-10 | F1 | Never render raw provider draft | Implemented (BA-38/40) | — |
| BV-F2-01 | F2 | Build refusal presentation component | Implemented (BA-38/40) | — |
| BV-F2-02 | F2 | Build citation renderer (bounded, attributed) | Implemented (BA-42) | EV-GATE-02 |
| BV-F2-04 | F2 | Build current-state availability indicator | Deferred | EV-GATE-07 (OPEN) |
| BV-F3-01 | F3 | Define citation-surface presentation spec | Ratified (BA-42) | EV-GATE-02 |
| BV-F4-01..07 | F4 | External integrations | Deferred | EV-GATE-01/04/06/07/08/10/12 (OPEN) |

**F-totals:** F1=10 (10 implemented), F2=4 (3 implemented, 1 deferred),
F3=4 (1 ratified, 3 governance), F4=7 (7 external). Total=25.

## 4. EV-GATE-02 Closure Status

| Criterion | Evidence | Status |
|-----------|----------|--------|
| Option B approval recorded | PRODUCT_OWNER_RATIFICATION_V1.md | PASS |
| Citation specification ratified | BOOK_V_CITATION_SURFACE_CONTRACT_V1.md | PASS |
| Reference-field security audit | CITATION_REFERENCE_SAFETY_V1.md | PASS |
| IV.6 citation metrics re-baselined | CITATION_METRIC_BASELINE_V1.md + citation_surface.py | PASS |
| Golden and negative controls pass | test_forge_book_v_citation_surface.py (26 tests) | PASS |
| No protected reference reaches UI | Safety tests + adapter _safe_ref_array | PASS |
| No IV.5 citation validation regression | Full regression 2,787/0/29 | PASS |
| Implementation contract independently reproducible | Deterministic tests | PASS |

**EV-GATE-02: All closure criteria met.** The gate may be marked CLOSED
upon product-owner confirmation of closure evidence.

## 5. BV-F2-02 Verdict

**ADMITTED** (after EV-GATE-02 closure). The expanded evidence card renderer
is implemented in `app/forge/book_v/ui/components.py` (depth-aware
`render_citation`/`render_citations`) and `app/forge/book_v/presentation/adapter.py`
(safety projection `_safe_ref_array`). All 26 citation surface tests pass.

## 6. BV-F3-01 Verdict

**RATIFIED.** The citation-surface presentation spec (OPTION B) is documented
in BOOK_V_CITATION_SURFACE_CONTRACT_V1.md with product-owner authorization
in PRODUCT_OWNER_RATIFICATION_V1.md.

## 7. Three-Depth Citation Behavior

| Depth | Rendered Fields | Example HTML |
|-------|----------------|--------------|
| BEGINNER | `source_ref_id`, `generation` | `<div class="citation citation-depth-beginner"><span class="citation-ref-id">CL.XAU.GAME.001</span><span class="citation-generation">XAU.GAME</span></div>` |
| OPERATOR | + `source_ref_type`, `source_status` | Adds `<span class="citation-type">CLAIM</span><span class="citation-status">VALIDATED</span>` |
| RESEARCHER | + `provenance_refs`, `evidence_refs` (filtered) | Adds `<span class="citation-provenance-refs">...</span><span class="citation-evidence-refs">...</span>` |

## 8. Remaining Operational Dependencies

| Dependency | Gate | Status | Blocks Citation Surface? |
|------------|------|--------|-------------------------|
| Live LLM provider | EV-GATE-01 | OPEN | No |
| Commercial entitlement | EV-GATE-04 | OPEN | No (OPTION B has no entitlement gating) |
| Real current-market data | EV-GATE-07 | OPEN | No |
| Durable historical snapshots | EV-GATE-08 | OPEN | No |
| Shared abuse store | EV-GATE-06 | OPEN | No |
| Real semantic retrieval index | EV-GATE-10 | OPEN | No |
| Human/operator review | EV-GATE-12 | OPEN | No |

BG-C remains BLOCKED regardless of EV-GATE-02 status.

## 9. What This Supplement Does NOT Do

- Does not close EV-GATE-02 without product-owner confirmation.
- Does not implement production deployment.
- Does not modify Book IV source, tests, or fixtures.
- Does not introduce new routes or migrations.
- Does not begin live provider or market integration.
- Does not claim production readiness.