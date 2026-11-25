# CITATION_REFERENCE_SAFETY_V1.md

**BA-42 — Book V Citation Surface — Citation Reference Safety Audit**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `8cd0a204c1c592898836f327d7e7b0d52e0311f4`
**Mode:** Independent security audit. No IV.5 source modified.

## 1. Audit Scope

Inspected files:

- `app/forge/ask_cerebus/answer/citations.py` (IV.5 `render()`, `collect()`)
- `app/forge/ask_cerebus/answer/schema.py` (IV.5 `CitationRef`)
- `app/forge/ask_cerebus/answer/resolution.py` (IV.5 `PackageIndex`, `ResolvedItem`)
- `app/forge/ask_cerebus/context/schema.py` (IV.3 `ContextItem`)
- `app/forge/book_v/presentation/adapter.py` (Book V `PresentationAdapter`)
- `app/forge/book_v/presentation/model.py` (Book V `BookVCitation`)
- `app/forge/book_v/ui/components.py` (Book V `render_citation()`)

## 2. Critical Finding — Unchecked Nested References

### 2.1 The finding

`citations.py::render()` applies `is_internal_ref()` only to `source_ref_id`:

```python
source_ref_id = entry.item.source_ref_id
if not source_ref_id or is_internal_ref(source_ref_id):
    return None
return CitationRef(
    source_ref_id=source_ref_id,
    source_ref_type=entry.item.source_ref_type,
    source_status=entry.item.source_status,
    provenance_refs=tuple(entry.item.provenance_refs),   # <-- NOT checked
    evidence_refs=tuple(entry.item.evidence_refs),       # <-- NOT checked
    generation=entry.item.generation,
)
```

`provenance_refs` and `evidence_refs` are copied from `ContextItem` into
`CitationRef` **without any per-element `is_internal_ref()` check**. No other
validation layer inspects individual array elements:

- `ContextItem.provenance_refs` / `ContextItem.evidence_refs` are plain
  `tuple[str, ...] = ()` with no validation in the dataclass.
- `PackageIndex.build()` uses `evidence_refs` as lookup keys in `item_refs()`
  but does not validate their format.
- `collect()` de-duplicates by `source_ref_id` only; it does not scan array
  elements.

### 2.2 Adversarial values that would pass undetected

A `ContextItem` could carry any of the following inside `provenance_refs` or
`evidence_refs`, and `render()` would copy them verbatim into `CitationRef`:

| Adversarial value | Pattern matched by `is_internal_ref()` | Status in `render()` |
|-------------------|----------------------------------------|----------------------|
| `ROW.12345` | `^ROW\.` | Copied unchecked |
| `CTX.internal` | `^CTX\.` | Copied unchecked |
| `ITEM:42` | `^ITEM[._:]` | Copied unchecked |
| `550e8400-e29b-41d4-a716-446655440000` | UUID prefix regex | Copied unchecked |
| `object_id` | token `"object_id"` | Copied unchecked |
| `item_id` | token `"item_id"` | Copied unchecked |
| `row_id` | token `"row_id"` | Copied unchecked |
| `table:users` | token `"table:"` | Copied unchecked |
| `sql:SELECT *` | token `"sql:"` | Copied unchecked |
| `traceback` | token `"traceback"` | Copied unchecked |
| `../etc/passwd` | token `"../"` | Copied unchecked |
| `\\server\share` | token `"\\"` | Copied unchecked |
| `PKG.secret` | `^PKG\.` | Copied unchecked |
| `MFD.digest` | `^MFD\.` | Copied unchecked |

### 2.3 Source identity and value format

- `provenance_refs`: declared on `ContextItem` as `tuple[str, ...]`, sourced
  from IV.3 context construction. No format constraint beyond being strings.
- `evidence_refs`: declared on `ContextItem` as `tuple[str, ...]`, sourced
  from IV.3 context construction. Used as `PackageIndex` lookup keys via
  `item_refs()`, but no format validation.

### 2.4 Authorization and exposure classification

Neither array is individually authorized. The BA-41 audit classified both as
"SAFE TO DISPLAY" at the DTO level, but this classification does not extend to
individual array elements. The mandatory security qualification in
PRODUCT_OWNER_RATIFICATION_V1.md §3 requires per-element verification.

## 3. Safety Decision

**`provenance_refs` and `evidence_refs` are NOT ADMITTED for direct rendering
without per-element safety projection.**

The IV.5 `render()` function is frozen production logic and cannot be modified
without separate authorization. The safety projection is therefore applied at
the Book V presentation adapter layer (`PresentationAdapter._present_answer`),
which is authorized ("strictly necessary Book V citation safety projection").

### 3.1 Correction applied

`PresentationAdapter._present_answer` now filters every element of
`provenance_refs` and `evidence_refs` through `is_internal_ref()` before
projecting into `BookVCitation`. Elements matching any internal-reference
pattern are excluded. Empty arrays remain valid.

This does not modify IV.5 source, does not weaken `is_internal_ref()` or
`CITATION_OUTSIDE_PACKAGE`, and does not invent provenance.

## 4. Per-Field Audit Results

| Field | Source | Format verified | Authorization | Internal ID check | Hidden evidence | Protected enumeration | Generation consistency | Book II constraints | Package-authorized only |
|-------|--------|-----------------|---------------|-------------------|-----------------|----------------------|------------------------|---------------------|------------------------|
| `source_ref_id` | IV.3 → IV.5 `CitationRef` | Non-internal via `is_internal_ref()` | IV.5 validation | ✅ Explicit | ✅ Blocked | ✅ Blocked | N/A | ✅ Package only | ✅ |
| `source_ref_type` | IV.3 → IV.5 `CitationRef` | Closed vocabulary | IV.5 validation | ✅ N/A (type) | ✅ N/A | ✅ N/A | N/A | ✅ Package only | ✅ |
| `source_status` | IV.3 → IV.5 `CitationRef` | Closed vocabulary | IV.5 validation | ✅ N/A (status) | ✅ N/A | ✅ N/A | N/A | ✅ Package only | ✅ |
| `provenance_refs` | IV.3 `ContextItem` | String tuple | **Not individually** | ❌ Not in IV.5 | ⚠️ Filtered at Book V | ⚠️ Filtered at Book V | N/A | ✅ Package only | ⚠️ Filtered at Book V |
| `evidence_refs` | IV.3 `ContextItem` | String tuple | **Not individually** | ❌ Not in IV.5 | ⚠️ Filtered at Book V | ⚠️ Filtered at Book V | N/A | ✅ Package only | ⚠️ Filtered at Book V |
| `generation` | IV.2 → IV.5 `CitationRef` | String | IV.5 validation | ✅ N/A | ✅ N/A | ✅ N/A | ✅ Preserved verbatim | ✅ Package only | ✅ |

## 5. Test Coverage

Adversarial test cases verify that each of the following, when placed inside
`provenance_refs` or `evidence_refs`, is excluded from the rendered `BookVCitation`:

- `PKG.*`, `CTX.*`, `ROW.*`, `ITEM.*` prefixed references
- Internal UUIDs
- `object_id`, `claim_id`, `evidence_id` tokens
- File paths (`../`, `\`)
- SQL references (`table:`, `sql:`)
- `traceback`
- Unauthorized evidence aliases

Ordinary values (`PV.*`, `EV.*`, `CL.*`) pass through unchanged.

## 6. Residual Risk

The IV.5 `render()` function still copies unchecked arrays into `CitationRef`.
Any consumer that reads `CitationRef.provenance_refs` / `CitationRef.evidence_refs`
directly (bypassing the Book V adapter) is exposed to the unchecked values.
The Book V UI consumes only `BookVCitation` (post-filter), so the UI surface is
protected. Direct `CitationRef` consumers outside Book V remain a residual risk
requiring separate IV.5 authorization to fix.