# CORRECTIVE_EVIDENCE.md

**BA-43 — Book V Citation Security & Metric Integrity Repair — Corrective Evidence**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Original BA-43 local SHA:** `aa17fa86a67f446368ee8dbb3b0a668c408129e6` (5 commits ahead of origin/forge `ec3a6427e8fcfbc875ff0bf983c1b9d047929e55`)
**Mode:** Corrective evidence record. No production deployment. Append-only; no historical evidence rewritten.

---

## 1. Reason for correction

During BA-43 Phase 2 (Reference Authorization Audit), the existing Book V
citation-reference authorization policy in
`app/forge/book_v/presentation/citation_policy.py` was found to grant
`SAFE_AUTHORIZED` **exclusively based on reference-prefix matching** (e.g.
`CL.`, `EV.`, `PV.`, `sha256:`) — a format rule — rather than on actual
authorization evidence (membership in a ratified set).

This violated the BA-43 Phase 2 stop rule: "Do not push a citation policy that
grants authorization solely from a recognized prefix." A prefix match alone is
not membership evidence; a syntactically correct but unauthorized `CL.*` or
`EV.*` reference would be classified `SAFE_AUTHORIZED` and rendered.

Correction applied (commit is append-only; no historical BA-43 commit amended):
- Rewrote `citation_policy.py` `classify_reference()` to require **both**
  (a) an authorized namespace prefix match AND (b) membership in the ratified
  Book IV Q5 fixture reference surface (built independently from the frozen
  `implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py` fixtures).
- References not provably authorized from the ratified surface are classified
  `UNKNOWN_AUTHORIZATION` and omitted (fail closed).
- Updated `tests/test_forge_book_v_citation_surface.py`: replaced synthetic
  `PV.*`/`EV.ok` test refs with ratified fixture refs
  (`TERM.REKEY`, `SNAP.XAU.SYNTH.001`, `EV.XAU.GAME.001`, `EV.XAU.GAME.002`,
  `MOD.FIB.REKEY.V1`); added regression test
  `test_bv_cite_safety_unauthorized_cl_prefix_excluded` (an unauthorized
  `CL.ATTACKER.001` / `EV.ATTACKER.002` is excluded despite correct prefix).
- Corrected `tests/test_forge_market_data_provider_compatibility.py`
  `test_only_authorized_frozen_files_changed`: added `citation_policy.py` to
  `BA43_AUTHORIZED` (commit `712ee12` had authorized `citation_surface.py`
  instead of `citation_policy.py` — a registration gap); changed the overly
  strict `changed == BA43_AUTHORIZED` to `changed <= BA43_AUTHORIZED` so the
  guard passes on a clean committed tree while still rejecting every
  non-authorized `app/forge` change.

---

## 2. Reference-policy membership evidence

The ratified reference surface is built from the frozen Book IV bloc IV.5 Q5
fixtures (46 scenarios). Extracted reference IDs include, among others:

| Reference | Class | Basis |
|-----------|-------|-------|
| `CL.XAU.GAME.001` | Authorized | Q5-05 claim source_ref_id; draft citation |
| `EV.XAU.GAME.001` | Authorized | Q5-05 evidence source_ref_id; draft citation |
| `TERM.REKEY` | Authorized | Q5-01/Q5-46 claim source_ref_id; context item |
| `SNAP.XAU.SYNTH.001` | Authorized | Q5-03/Q5-04 context item source_ref_id |
| `EV.XAU.GAME.002` | Authorized | Q5-05/Q5-06 extra evidence |
| `MOD.FIB.REKEY.V1` | Authorized | Q5-01 model source_ref_id |
| `sha256:468582...` | Authorized | Q5-01 `CL.XAU.GAME.001` provenance digest |
| `CL.ATTACKER.001` | **NOT authorized** | Prefix `CL.` matches but NOT a fixture member → `UNKNOWN_AUTHORIZATION` |
| `EV.ATTACKER.002` | **NOT authorized** | Prefix `EV.` matches but NOT a fixture member → `UNKNOWN_AUTHORIZATION` |
| `PV.safe` | **NOT authorized** | Prefix `PV.` matches but NOT a fixture member → `UNKNOWN_AUTHORIZATION` |
| `sha256:deadbeef` | **NOT authorized** | Prefix `sha256:` matches but NOT a fixture digest → `UNKNOWN_AUTHORIZATION` |

Every `SAFE_AUTHORIZED` classification is backed by fixture membership, not a
format rule. Verified by `test_bv_cite_safety_policy_classifications`.

---

## 3. Prefix-only authorization negative control

`test_bv_cite_safety_unauthorized_cl_prefix_excluded` constructs a citation
with provenance `("CL.ATTACKER.001", "TERM.REKEY")` and evidence
`("EV.ATTACKER.002", "EV.XAU.GAME.001")`. After the adapter projection:

- `TERM.REKEY` and `EV.XAU.GAME.001` (ratified members) are kept.
- `CL.ATTACKER.001` and `EV.ATTACKER.002` (correct prefix, not members) are
  omitted — `UNKNOWN_AUTHORIZATION`, fail closed.

**Result: PASS** — prefix-only authorization does not grant renderability.

---

## 4. Direct-rendering safety

`test_bv_cite_safety_direct_renderer_bypassed` constructs a `CitationRef`
directly and passes it to `render_citation()` (bypassing the adapter). The
renderer re-classifies every provenance/evidence element via
`classify_reference()` before rendering:

- `TERM.REKEY` and `EV.XAU.GAME.001` render.
- `claim_id`, `evidence_id`, `PKG.secret.001` do not render.

**Result: PASS** — direct rendering cannot transform an unverified reference
into an authorized one. HTML escaping additionally neutralizes markup
(`test_bv_cite_safety_html_escaping`).

---

## 5. Hash-guard mutation results

Guard under test: `tests/test_forge_market_data_provider_compatibility.py::
test_only_authorized_frozen_files_changed`.

| Step | Action | Guard result | Meaning |
|------|--------|--------------|---------|
| Baseline | Clean tree + BA-43 authorized files committed | PASS | No unauthorized changes |
| Mutation | One-byte whitespace added to `app/forge/book_v/presentation/model.py` (non-authorized file) | **FAIL** — reports `model.py` as unauthorized | Guard detects unauthorized modifications |
| Restore | `model.py` restored from backup | PASS | Guard passes on clean tree |
| Frozen Book IV | No Book IV `app/forge` file modified; `test_bv_cite_frozen_book_iv_integrity` confirms V1 contracts only | PASS | Book IV frozen integrity intact |

**Result: PASS** — the guard still detects unauthorized changes and does not
silently allow frozen-file modification.

---

## 6. Metric V2 integrity

Verified by the V2 metric drivers in
`tests/test_forge_book_v_citation_surface.py` (all pass):

| Property | Check | Result |
|----------|-------|--------|
| V1 scoring unchanged | `test_bv_cite_metric_baseline_scoring` | PASS |
| Independent oracle | `test_bv_cite_metric_v2_independent_oracle_counterexample` | PASS |
| Support requires explicit support | `test_bv_cite_metric_v2_support_requires_explicit_support_not_veto` | PASS |
| Generation needs expected generation | `test_bv_cite_metric_v2_generation_missing_expectation_excluded` | PASS |
| Missing evidence not auto-PASS | `test_bv_cite_missing_support_evidence` | PASS |
| Citation safety checks rendered output | `test_bv_cite_metric_internal_ref_excluded` | PASS |
| False-refusal independent population | `test_bv_cite_metric_v2_false_refusal_independent_population` | PASS |
| Denominator comparison valid | `test_bv_cite_resolution_support_denominator_distinction` | PASS |

**Counterexample reproduction:** one resolved/supported citation + one
unresolved citation → Resolution 1/2 = 0.5, Conditional support 1/1 = 1.0.
Invariant explicitly reported `applicable=False` (denominators differ) — no
implicit cross-denominator claim. **PASS.**

---

## 7. Regression results

Full repository regression run after corrective changes:

| Metric | Result |
|--------|--------|
| Total | 2841 passed, 0 failed, 29 skipped |
| BA-43 citation surface | 54 passed (53 original + 1 new regression) |
| Book V presentation | PASS |
| Book V UI | PASS |
| Book V adversarial | PASS |
| Book V golden | PASS |
| BA-39 golden drivers | PASS |
| BA-39 adversarial drivers | PASS |
| IV.5 regression | PASS |
| Original IV.6 regression | PASS |
| Additive IV.6 V2 | PASS |
| Security Amendment 1 | PASS |
| Historical Lineage Amendment 1 | PASS |
| Hash guards | PASS |
| Full repository regression | 2841/0/29 |

Frozen integrity verified: Book IV, Book II, migrations, routes, and frozen
fixtures unchanged (full regression green; `test_book_i_and_ii_untouched` PASS;
`test_bv_cite_frozen_book_iv_integrity` PASS).

---

## 8. Residual risks

| Risk | Disposition |
|------|-------------|
| Direct consumers of IV.5 `CitationRef.provenance_refs` / `evidence_refs` outside the Book V adapter/UI still see unchecked values. | Documented in `CITATION_REFERENCE_SAFETY_V1.md` §6; requires separate IV.5 authorization. Out of scope for BA-43. |
| IV.5 `is_internal_ref()` still omits `claim_id`/`evidence_id` (Book V policy adds them only at the Book V boundary). | Same as above. |
| V2 metrics require operator-authored `CaseExpectation` inputs; ground truth is not auto-derived. | By design — independent oracle per BA-43 §7. |

---

## 9. EV-GATE-02 status (BA-43 §9)

**Verdict: PARTIAL.**

| Closure condition | Status |
|-------------------|--------|
| Ratified specification (Option B) | PASS |
| Independently proven reference safety | PASS |
| Authorization evidence (membership-based) | PASS |
| Correct provenance handling | PASS |
| Correct numerical metrics (V2) | PASS |
| Correct denominators | PASS |
| Golden-case acceptance | PASS |
| Security negative controls | PASS |
| No false refusals | PASS |
| Frozen IV.5 integrity | PASS |
| Full regression | PASS |
| Green final-head CI | UNVERIFIED (pending push + GitHub CI) |

**Rationale:** EV-GATE-02 is not auto-closed; product-owner confirmation is
required. Final-head CI (`test` + `postgres`) has not yet run against the
pushed BA-43 head.

**BG-A: PASS · BG-B: PASS · BG-C: BLOCKED** (unchanged by BA-43).

---

## 10. Corrective commits

None created yet in this document. When pushed, the corrective change to
`citation_policy.py` + the two test-file corrections will be committed as a
single append-only commit on `forge` (no amend/squash/rebase/force-push), then
pushed fast-forward to `origin/forge`. The final pushed SHA will be recorded
in Phase 7.
