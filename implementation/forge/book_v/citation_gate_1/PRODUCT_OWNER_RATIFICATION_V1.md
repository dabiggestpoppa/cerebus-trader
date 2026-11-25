# PRODUCT_OWNER_RATIFICATION_V1.md

**BA-42 — Book V Citation Surface — Product-Owner Ratification Record**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `8cd0a204c1c592898836f327d7e7b0d52e0311f4`
**Mode:** Governance record — records an explicit product-owner decision. No
production deployment authorized.

## 1. Decision Record

The product owner (EV-GATE-02 owner: Product/UX) has explicitly authorized the
**OPTION B — Expanded Evidence Card** as the Book V citation-presentation design,
subject to the security and evidence acceptance conditions in §2.

This ratifies the citation-surface presentation spec (BV-F3-01) and authorizes
deterministic implementation of BV-F2-02 (expanded evidence card renderer).

It does **not** close EV-GATE-02. EV-GATE-02 closes only when all closure
evidence in §6 passes.

## 2. Approved Design — OPTION B (Expanded Evidence Card)

### Depth-aware presentation

| Depth | Fields rendered per citation |
|-------|------------------------------|
| BEGINNER | `source_ref_id`, `generation` |
| OPERATOR | `source_ref_id`, `generation`, `source_ref_type`, `source_status` |
| RESEARCHER | All Operator fields + `provenance_refs`, `evidence_refs` |

Every displayed value originates from the ratified Book IV citation DTO
(`CitationRef`, projected verbatim by `PresentationAdapter` into `BookVCitation`).

### What is NOT authorized

- No interactive expansion (no detail-view toggle, no `aria-expanded` state).
- No provider call from the citation surface.
- No entitlement escalation.
- No source lookup or reference-ID resolution beyond the ratified package.
- No inferred source titles or human-readable name mapping.
- No numerical recomputation.
- No evidence-status promotion.

## 3. Mandatory Security Qualification

`provenance_refs` and `evidence_refs` may only be displayed after their **individual
contents have been verified as consumer-safe**. The governance proposal's
classification of these arrays as safe is **not sufficient by itself**.

The Book V presentation adapter applies per-element `is_internal_ref()` filtering
to every element of `provenance_refs` and `evidence_refs` before projection into
`BookVCitation`. Any element matching an internal reference pattern
(`PKG.*`, `MFD.*`, `CTX.*`, `ROW.*`, `ITEM.*`, UUID prefixes, `object_id`,
`item_id`, `row_id`, `table:`, `sql:`, `traceback`, `../`, `\`) is excluded
from the rendered surface.

`is_internal_ref()` and the IV.4 `CITATION_OUTSIDE_PACKAGE` rule are **not**
weakened. No IV.5 source is modified.

## 4. Authorized Source Changes

- Book V citation rendering (`app/forge/book_v/presentation/adapter.py`,
  `app/forge/book_v/ui/components.py`).
- Strictly necessary Book V citation safety projection (per-element reference
  filtering in the adapter).
- Additive IV.6 citation evaluation (new metrics, no frozen V1 modification).
- New tests and fixtures.
- New governance evidence (this document, CITATION_REFERENCE_SAFETY_V1.md,
  CITATION_METRIC_BASELINE_V1.md, IMPLEMENTATION_EVIDENCE.md,
  RATIFICATION_SUPPLEMENT_V1.md, BOOK_V_CITATION_SURFACE_CONTRACT_V1.md).

## 5. What Is NOT Authorized

- Live LLM provider integration (EV-GATE-01 OPEN).
- Live market data feed (EV-GATE-07 OPEN).
- Commercial entitlement implementation (EV-GATE-04 OPEN).
- New API routes or database migrations.
- Interactive citation extraction.
- Production deployment.
- Closing EV-GATE-02 without complete closure evidence.

BG-A: PASS · BG-B: PASS · BG-C: BLOCKED (unchanged by this ratification).

## 6. EV-GATE-02 Closure Evidence (Required Before Closure)

| # | Criterion | Status |
|---|-----------|--------|
| 1 | Explicit Option B approval recorded | PASS (this document) |
| 2 | Citation specification ratified | PASS (BOOK_V_CITATION_SURFACE_CONTRACT_V1.md) |
| 3 | Individual reference-field security audit passes | See CITATION_REFERENCE_SAFETY_V1.md |
| 4 | IV.6 citation metrics re-baselined | See CITATION_METRIC_BASELINE_V1.md |
| 5 | Golden and negative controls pass | See IMPLEMENTATION_EVIDENCE.md |
| 6 | No protected reference reaches the UI | See CITATION_REFERENCE_SAFETY_V1.md |
| 7 | No regression affects IV.5 citation validation | Regression suite green |
| 8 | Implementation contract independently reproducible | Deterministic tests green |

EV-GATE-02 status: **OPEN** pending completion of criteria 3–8 and test execution.