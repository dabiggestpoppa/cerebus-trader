# REFERENCE_SAFETY_REPAIR.md

**BA-43 — Book V Citation Security & Metric Integrity Repair — Reference Safety Repair**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `ec3a6427e8fcfbc875ff0bf983c1b9d047929e55` (BA-42 final head, CI green)
**Verified CI:** `45661865801` — test SUCCESS, postgres SUCCESS
**Mode:** Bounded implementation. Book IV frozen and unmodified. No production deployment.

## 1. Purpose

Document the correction of the incomplete nested-reference filtering defect
found during BA-42 verification: the Book V adapter filtered nested
references with IV.5 `is_internal_ref()`, but `claim_id` and `evidence_id`
(internal claim/evidence identity tokens) were not in the IV.5 token list
and therefore passed through to the rendered Researcher HTML. BA-43 §2
reproduces the defect; §3 fixes it.

## 2. Security defect reproduced (before fix)

The BA-42 test `test_bv_cite_safety_object_id_tokens` explicitly documented
and *allowed* `claim_id` and `evidence_id` to survive filtering:

| Reference | IV.5 `is_internal_ref()` | BA-42 test expectation | Rendered? |
|-----------|-------------------------|------------------------|-----------|
| `claim_id` | `False` (not a token) | allowed to pass | **Yes** (defect) |
| `evidence_id` | `False` (not a token) | allowed to pass | **Yes** (defect) |
| `object_id` / `item_id` / `row_id` | `True` | excluded | No |
| `PKG.*` / `MFD.*` / `CTX.*` / `ROW.*` / `ITEM.*` | `True` | excluded | No |
| UUID prefix | `True` | excluded | No |
| `table:` / `sql:` / `traceback` / `../` / `\` | `True` | excluded | No |

Reproduction confirmed `claim_id`, `evidence_id`, unknown aliases
(`UNKNOWN.ALIAS.001`, `Reference.XAU.001`, `cl.xau.game.001`), and
safe-looking unauthorized references all reached the rendered Researcher
HTML alongside legitimate `PV.ok` / `EV.ok` values.

## 3. Corrected reference-policy behavior

### 3.1 New Book V-owned policy

Created `app/forge/book_v/presentation/citation_policy.py` (new file, no IV.5
modification). It defines the versioned policy
`BOOK_V_CITATION_REFERENCE_POLICY_V1` with four classifications:

| Classification | Meaning | Renderable? |
|----------------|---------|-------------|
| `SAFE_AUTHORIZED` | In the ratified package namespace and no internal pattern | Yes |
| `INTERNAL_OR_PROTECTED` | Internal token/path/alias/UUID | Never |
| `UNKNOWN_AUTHORIZATION` | Well-formed but not established as authorized | No (incomplete provenance) |
| `MALFORMED` | Empty, whitespace, or non-string | No |

The internal surface is a **superset** of IV.5 `is_internal_ref()`: it adds
`claim_id` and `evidence_id` (the residual risk documented in
`CITATION_REFERENCE_SAFETY_V1.md` §6), plus `ITEM_` and the full token set.
A naming-pattern pass is **not** authorization: membership in the ratified
package namespace (`CL.`, `EV.`, `MOD.`, `TERM.`, `SETUP.`, `SNAP.`,
`GENERAL.`, `DOC.`, `NEG.`, `QC.`, `LIM.`, `PV.`, `sha256:`) is required.
IV.5 `is_internal_ref()` and `CITATION_OUTSIDE_PACKAGE` are **not** read,
modified, or weakened.

### 3.2 Adapter change

`PresentationAdapter._present_answer` now projects
`provenance_refs`/`evidence_refs` through
`_authorized_ref_array()` (classify → only `SAFE_AUTHORIZED`), replacing the
previous `_safe_ref_array()` per-element `is_internal_ref()` filter. The old
helper is retained for compatibility. Original ordering is preserved; no
replacement references are invented; omitted nested references are the
rendered record of incomplete provenance.

### 3.3 UI defense-in-depth

`render_citation()` now re-classifies every provenance/evidence reference
through `classify_reference()` before rendering, so direct calls to the
public renderer cannot bypass the safety rule.

## 4. Corrected behavior matrix (after fix)

| Reference category | Example | Adapter output | Rendered HTML? |
|--------------------|---------|----------------|----------------|
| Authorized claim | `CL.XAU.GAME.001` | kept | Yes |
| Authorized evidence | `EV.XAU.GAME.001` | kept | Yes |
| Authorized provenance | `PV.ok`, `sha256:...` | kept | Yes |
| Internal token `claim_id` | `claim_id` | omitted | No |
| Internal token `evidence_id` | `evidence_id` | omitted | No |
| Internal `object_id`/`item_id`/`row_id` | `object_id` | omitted | No |
| `PKG.*`/`MFD.*`/`CTX.*`/`ROW.*`/`ITEM.*` | `PKG.secret.001` | omitted | No |
| UUID | `550e8400-...` | omitted | No |
| `table:`/`sql:`/`traceback`/`../`/`\` | `table:users` | omitted | No |
| Unknown alias | `UNKNOWN.ALIAS.001` | omitted | No |
| Safe-looking unauthorized | `Reference.XAU.001` | omitted | No |
| Empty/malformed | `""`, `123` | omitted | No |
| Ordering | `PV.002, PKG.secret, PV.001` | `PV.002, PV.001` | Yes (order preserved) |

## 5. Source changes

| File | Change |
|------|--------|
| `app/forge/book_v/presentation/citation_policy.py` | **New.** Book V-owned citation-reference authorization policy V1 (`classify_reference`, `is_renderable_reference`, `ReferenceSafety`). |
| `app/forge/book_v/presentation/adapter.py` | `_present_answer` uses `_authorized_ref_array()` for `provenance_refs`/`evidence_refs`; imports `classify_reference`, `ReferenceSafety` from `citation_policy`; retains `_safe_ref_array()` for compatibility. |
| `app/forge/book_v/ui/components.py` | `render_citation()` filters provenance/evidence refs through `classify_reference()` before rendering (defense in depth); imports policy. |
| `tests/test_forge_book_v_citation_surface.py` | Corrected `test_bv_cite_safety_object_id_tokens` to assert `claim_id`/`evidence_id` exclusion; added BA-43 safety drivers (`test_bv_cite_safety_unknown_authorization_excluded`, `test_bv_cite_safety_malformed_excluded`, `test_bv_cite_safety_policy_classifications`, `test_bv_cite_safety_direct_renderer_bypassed`, `test_bv_cite_safety_html_escaping`, `test_bv_cite_safety_multiple_citation_ordering`, `test_bv_cite_safety_generation_preserved`, `test_bv_cite_safety_historical_source_integrity`, `test_bv_cite_depth_researcher_internal_refs_excluded_in_html`). |

## 6. What was NOT changed

IV.5 `citations.py::render()`, `is_internal_ref()`, `CITATION_OUTSIDE_PACKAGE`,
all frozen Book IV contracts, Q1–Q5 fixtures, EV-001–EV-178, answer/refusal
identities, routes, migrations, provider configuration. No source generation
is modified; no historical evidence is promoted.

## 7. Residual risk

Direct consumers of IV.5 `CitationRef.provenance_refs` / `CitationRef.evidence_refs`
outside the Book V adapter/UI still see unchecked values. This is the same
residual risk documented in `CITATION_REFERENCE_SAFETY_V1.md` §6 and requires
separate IV.5 authorization to fix; it is out of scope for BA-43.

## 8. Tests covering this repair

`test_bv_cite_safety_object_id_tokens`, `test_bv_cite_safety_internal_provenance_ids`,
`test_bv_cite_safety_internal_evidence_ids`, `test_bv_cite_safety_path_and_sql_refs`,
`test_bv_cite_safety_traceback_token`, `test_bv_cite_safety_empty_arrays_valid`,
`test_bv_cite_safety_unknown_authorization_excluded`,
`test_bv_cite_safety_malformed_excluded`, `test_bv_cite_safety_policy_classifications`,
`test_bv_cite_safety_direct_renderer_bypassed`, `test_bv_cite_safety_html_escaping`,
`test_bv_cite_safety_multiple_citation_ordering`,
`test_bv_cite_depth_researcher_internal_refs_excluded_in_html`.
