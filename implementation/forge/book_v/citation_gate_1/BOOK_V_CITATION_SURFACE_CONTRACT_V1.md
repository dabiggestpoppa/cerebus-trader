# BOOK_V_CITATION_SURFACE_CONTRACT_V1

**BA-42 — Book V Citation Surface — Versioned Governance Contract V1**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `8cd0a204c1c592898836f327d7e7b0d52e0311f4`
**Contract version:** `BOOK_V_CITATION_SURFACE_V1`
**Status:** Ratified (product-owner decision recorded in PRODUCT_OWNER_RATIFICATION_V1.md)
**EV-GATE-02:** OPEN (pending closure evidence per PRODUCT_OWNER_RATIFICATION_V1.md §6)

## 1. Product-Owner Authorization

The product owner (EV-GATE-02 owner: Product/UX) has authorized OPTION B —
Expanded Evidence Card — as the Book V citation-presentation design. The
decision is recorded in PRODUCT_OWNER_RATIFICATION_V1.md.

## 2. Field Eligibility by Depth

| Field | BEGINNER | OPERATOR | RESEARCHER | Classification |
|-------|----------|----------|------------|----------------|
| `source_ref_id` | ✅ | ✅ | ✅ | SAFE TO DISPLAY |
| `generation` | ✅ | ✅ | ✅ | SAFE TO DISPLAY |
| `source_ref_type` | ❌ | ✅ | ✅ | SAFE TO DISPLAY |
| `source_status` | ❌ | ✅ | ✅ | SAFE TO DISPLAY |
| `provenance_refs` | ❌ | ❌ | ✅ (filtered) | SAFE TO DISPLAY (per-element filtered) |
| `evidence_refs` | ❌ | ❌ | ✅ (filtered) | SAFE TO DISPLAY (per-element filtered) |

`provenance_refs` and `evidence_refs` are filtered per-element through
`is_internal_ref()` at the Book V adapter before projection. Elements matching
internal-reference patterns are excluded from the rendered surface.

## 3. Source Attribution Rules

- Every displayed value originates from the ratified Book IV citation DTO
  (`CitationRef`, projected verbatim by `PresentationAdapter` into `BookVCitation`).
- `source_ref_id` is an authorized package reference, never an internal row or
  object ID.
- No inferred source titles or human-readable name mapping.
- No provider call, no source lookup, no entitlement escalation from the
  citation surface.
- A source may be cited only if the previously ratified Book IV answer already
  authorizes that source. No new citations are constructed by looking up
  reference IDs.

## 4. Historical-Source Labeling

- Model `generation` is preserved verbatim from the source DTO.
- Historical designation is conveyed through `source_status` and `generation`;
  no generation is upgraded or promoted (historical → current).
- `epistemic_label` and `support_classification` are not rendered on the
  citation surface (governance-unresolved pending EV-GATE-09/EV-GATE-10 input).

## 5. Missing-Evidence Behavior

- Missing `provenance_refs` / `evidence_refs` (empty tuple) renders as no
  provenance/evidence references — never fabricated.
- Unresolvable citations are refused at IV.5 (`CITATION_UNRESOLVED`) before
  reaching the Book V surface; Book V never renders unresolved citations.
- Missing evidence does not convert to fabricated evidence.

## 6. Refusal Presentation

- All six IV.5 refusal codes preserved:
  `ACCESS_NOT_ENTITLED`, `AMBIGUOUS_SCOPE`, `MODEL_VERSION_UNAVAILABLE`,
  `CURRENT_DATA_UNAVAILABLE`, `SETUP_NOT_ENCODED`, `INSUFFICIENT_EVIDENCE`.
- Refusals render per F-07a Option C: `code` (primary reason), `detail`
  (consumer-safe prose), `findings` (supporting validation findings),
  `limitations` (inherited restrictions alongside, never merged).
- Empty `limitations` tuple is valid; never synthesized.
- A refusal never renders as a successful answer (no sections, claims,
  citations, or numbers).

## 7. Accessibility

- Semantic HTML: `<section>`, `<h3>`, `<ul>`, `<li>`.
- ARIA labels on all interactive and status elements.
- `role="alert"` and `aria-live="polite"` on refusals.
- Depth badge conveys text label (not color alone).
- Refusal code conveyed as text (not color alone).
- All user-provided text HTML-escaped before rendering.

## 8. Citation Ordering and Deduplication

- Citations preserve IV.5 first-seen order (from `collect()`).
- De-duplication by rendered `source_ref_id` identity (from `collect()`).
- Original citation order is preserved; no reordering at the UI layer.

## 9. Deterministic Serialization

- All rendering functions are pure: deterministic functions of the presentation
  model.
- Same input → same HTML payload across executions.
- No network, no wall clock, no randomness, no state mutation.

## 10. Non-Acceptance Conditions

Citation-surface acceptance is NOT granted if any of the following:

1. BV-F2-02 or BV-F3-01 implemented before EV-GATE-02 closes with evidence
   (ratified spec + IV.6 metrics re-baselined).
2. The citation surface exposes any INTERNAL-ONLY field
   (`object_id`, `claim_id`, `evidence_id`, `result_value`, `text`,
   `score`, `exposure`, `trust_class`, `item_id`, `text_sha256`).
3. The citation surface invents provenance, substitutes evidence, changes
   generation, promotes historical to current, or bypasses IV.5 validation.
4. `is_internal_ref()` or `CITATION_OUTSIDE_PACKAGE` enforcement is weakened.
5. `provenance_refs` or `evidence_refs` elements are rendered without per-element
   `is_internal_ref()` filtering.
6. Any non-acceptance condition from BA-39 ACCEPTANCE.md §4 is violated.
7. Book IV regression baseline regresses (must remain 0 failed).
8. Interactive expansion, provider call, entitlement escalation, or source
   lookup is introduced on the citation surface.

## 11. Frozen Integrity

The following are NOT modified by this contract:

- Book I canonical catalog.
- Book II authorization.
- Book III intelligence.
- IV.1–IV.5 production logic (including `citations.py::render()`).
- Original IV.6 oracle and scoring.
- Original EV-001–EV-178 fixtures.
- Original scoring versions.
- Frozen routes.
- SQL migrations.
- Provider configuration.
- Existing response identities.

Authorized changes: Book V citation rendering, Book V citation safety
projection, additive IV.6 citation evaluation, new tests and fixtures, new
governance evidence.