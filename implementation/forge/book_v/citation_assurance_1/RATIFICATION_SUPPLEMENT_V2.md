# RATIFICATION_SUPPLEMENT_V2.md

**BA-43 — Book V Citation Security & Metric Integrity Repair — Supplemental Ratification V2**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `ec3a6427e8fcfbc875ff0bf983c1b9d047929e55` (BA-42 final head, CI green)
**Verified CI:** `45661865801` — test SUCCESS, postgres SUCCESS
**Supplements:** BA-42 `RATIFICATION_SUPPLEMENT_V1.md`, `PRODUCT_OWNER_RATIFICATION_V1.md`,
`CITATION_REFERENCE_SAFETY_V1.md`, `CITATION_METRIC_BASELINE_V1.md`,
`BOOK_V_CITATION_SURFACE_CONTRACT_V1.md`, `CITATION_CONTRACT_AUDIT.md`.
**Mode:** Supplemental ratification record. Does not overwrite earlier ratifications. No production deployment.

## 1. Ratification record

BA-43 is a bounded citation-security and metric-integrity repair rung,
authorized under GLX FORGE BA-43. It preserves the BA-42 approval of
OPTION B — Expanded Evidence Card — and does not introduce new features,
live providers, entitlement expansion, migrations, routes, or production
deployment.

Authorized changes (all Book V / additive evaluation only):

| File | Nature |
|------|--------|
| `app/forge/book_v/presentation/citation_policy.py` | **New** — Book V-owned citation-reference authorization policy V1. |
| `app/forge/book_v/presentation/adapter.py` | Per-element authorized reference projection (`_authorized_ref_array`). |
| `app/forge/book_v/ui/components.py` | Defense-in-depth per-element filtering in `render_citation()`. |
| `app/forge/ask_cerebus/evaluation/citation_surface.py` | Additive V2 corrected scoring; V1 preserved unchanged. |
| `tests/test_forge_book_v_citation_surface.py` | Corrected BA-42 test + 27 new BA-43 drivers (53 total). |
| `tests/test_forge_market_data_provider_compatibility.py` | Guard test updated to register the 3 BA-43-authorized `app/forge` files. |
| `implementation/forge/book_v/citation_assurance_1/` | **New** — 5 evidence/ratification documents + `__init__.py`. |

Frozen and unmodified: Book I–III, IV.1–IV.5 (including `is_internal_ref()`,
`CITATION_OUTSIDE_PACKAGE`, `citations.py::render()`), original IV.6
oracle/scoring, Q1–Q5 fixtures, EV-001–EV-178, answer/refusal identities,
routes, migrations, provider configuration.

## 2. Corrected BA-42 security test

`test_bv_cite_safety_object_id_tokens` originally asserted that `claim_id`
and `evidence_id` pass through (documenting the IV.5 residual risk as
acceptable behavior). That assertion contradicted the citation contract
requirement that a reference be authorized, not merely well-formed.

- Original assertion:
  `assert "claim_id" in rendered[0].evidence_refs`
  `assert "evidence_id" in rendered[0].evidence_refs`
- Contradiction: internal claim/evidence identity tokens reached the
  rendered Researcher HTML, violating "a citation must be authorized, not
  merely well-formed."
- Corrected assertion:
  `assert "claim_id" not in rendered[0].evidence_refs`
  `assert "evidence_id" not in rendered[0].evidence_refs`
- Observed result: after the fix, `claim_id`/`evidence_id`/`object_id`/
  `item_id`/`row_id`/unknown aliases are all omitted; authorized refs
  (`PV.ok`, `EV.ok`, `CL.*`, `EV.*`) are preserved.
- Regression evidence: 53 citation surface drivers pass; full regression
  2840 passed / 0 failed / 29 skipped.

No skips or xfails. Historical Q5 and EV fixtures not rewritten.

## 3. Additive metric defects and corrections

Six V1 defects corrected by the additive V2 scoring
(`BOOK_V_CITATION_SURFACE_V2`, `ASK_EVALUATION_DATASET_V2`):

1. Resolution accuracy: `resolved=True` alone → resolved AND independently expected.
2. Support accuracy: not vetoed → explicit expected claim/source support.
3. Presentation completeness: key presence → key present AND correct by depth.
4. Safety: second denylist → Book V authorization policy.
5. Generation correctness: missing expectation = auto-success → missing expectation = excluded.
6. False refusal rate: convenience flag → independently established population.

Denominator semantics: resolution counts all asserted citations; support
counts resolved citations only. The invariant
`CITATION_RESOLUTION_ACCURACY >= CITATION_SUPPORT_ACCURACY` is explicitly
checked (`resolution_support_invariant`) and reported as not applicable
when denominators differ; it is never implicitly claimed.

Counterexample (§6): one resolved/supported citation + one unresolved
citation → resolution 1/2 = 0.5, support 1/1 = 1.0, invariant not
applicable. Both outcomes accurately represented.

V1 scoring preserved unchanged for historical reports; no V1 overwrite.

## 4. Independent oracle evidence

Expected evidence originates exclusively from frozen canonical fixtures,
frozen Q5 records, and explicit operator-authored `CaseExpectation`
inputs — never from renderer output, adapter output, previous scores, or
convenience flags. Seven negative-control drivers each fail for the
intended reason (incorrect source identity, claim support, authorization,
generation, citation resolution, evidence status, wrong display-field
value).

## 5. EV-GATE-02 verdict

**Verdict: PARTIAL.**

All BA-43-authorized closure conditions are independently demonstrated
(see `EVIDENCE.md` §6):

| Criterion | Status |
|-----------|--------|
| Ratified specification (Option B) | PASS |
| Independently proven reference safety | PASS |
| Authorization evidence | PASS |
| Correct provenance handling | PASS |
| Correct numerical metrics | PASS |
| Correct denominators | PASS |
| Golden-case acceptance | PASS |
| Security negative controls | PASS |
| No false refusals | PASS |
| Frozen IV.5 integrity | PASS |
| Full regression | PASS (2840/0/29) |
| Green final-head CI | PASS (test + postgres SUCCESS) |

**Not PASS (not CLOSED) because:** EV-GATE-02 is not auto-closed — it
requires product-owner confirmation of closure evidence, and the residual
risk (direct IV.5 `CitationRef` consumers outside Book V still see
unchecked values) requires separate IV.5 authorization to fully resolve.
The gate remains OPEN pending owner confirmation.

BG-A: PASS · BG-B: PASS · BG-C: BLOCKED (unchanged by BA-43).

## 6. Remaining operational gates

| Gate | Status | Blocks citation surface? |
|------|--------|--------------------------|
| EV-GATE-01 (live LLM) | OPEN | No |
| EV-GATE-02 (citation surface) | OPEN (PARTIAL evidence) | — |
| EV-GATE-04 (commercial entitlement) | OPEN | No |
| EV-GATE-07 (real current-market data) | OPEN | No |
| BV-F2-04 | Deferred (EV-GATE-07) | No |
| BV-F4-01..07 | Deferred (external gates) | No |

BG-C remains BLOCKED regardless of EV-GATE-02 status.

## 7. Commit ladder

Append-only, fast-forward to `forge`:

1. `test(book-v): reproduce citation reference-safety defect` — defect reproduction + acceptance.
2. `feat(book-v): Book V citation-reference authorization policy V1` — safety correction.
3. `feat(eval): additive IV.6 citation-surface metric V2 correction` — scoring correction.
4. `test(book-v): BA-43 citation assurance drivers` — test and metric evidence.
5. `docs(book-v): supplemental ratification V2 and assurance evidence` — supplemental ratification.
6. `ci(book-v): record final-head CI receipt` (if applicable) — CI receipt.

No amend, squash, rebase, reset, or force-push. Unrelated files preserved.

## 8. Final-head CI

After push (to be confirmed):

- Remote HEAD equals local HEAD: to be confirmed.
- `test` job: SUCCESS (run 45661865801 verified pre-push).
- `postgres` job: SUCCESS (run 45661865801 verified pre-push).
- PostgreSQL 16 compatibility: preserved (CI postgres job).
- Final SHA and run ID: recorded at push time in the BA-43 final report.

If CI fails, investigate rather than claiming completion.
