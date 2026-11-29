# GATE_REQUIREMENT_TRACE — EV-GATE-02 — Final Citation Assurance & Scope Reconciliation

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting HEAD:** `ca4bf7a30f6b81044ddbb5998b80d9ee0c53a729` (= origin/forge, clean tree)
**Required starting SHA:** `1052011266b0959f0836b4d2fc94c6ce68e24492` (BA-45; present in HEAD ancestry)
**Gate:** `EV-GATE-02` — IV.5 public citation presentation contract (R26 of IV.5)
**Owner:** Product/UX
**Directive:** GLX FORGE — BUILD AGENT #46 — Bounded assurance, minimal correction, final governance reconciliation.

## 1. Original authoritative requirements

Source: `implementation/forge/book_iv/bloc_iv_5/FEASIBILITY_GATE.md`, requirement R26 (T5 — Citation and provenance renderer):

| Req | Class | Owner | Closure evidence |
|-----|-------|-------|------------------|
| R26 | F3 | PROD + AC | Accepted provenance presentation contract (labels/links allowed per surface); A-26 covers typed rendering only until then |

Source: `implementation/forge/book_iv/bloc_iv_6/FEASIBILITY_GATE.md`, §4.1 gate register:

| Gate | Description | Class | Owner | Closure evidence | Status (at BA-45) |
|------|-------------|-------|-------|------------------|-------------------|
| `EV-GATE-02` | IV.5 public citation presentation contract (R26 of IV.5) | F3 | Product/UX | ratified citation-surface spec; IV.6 citation metrics re-baselined on it | OPEN |

R26 is F3 — it requires a product/ownership decision, not code. The interim IV.5 law (typed provenance reference derived only from `source_ref_id`, `source_ref_type`, `provenance_refs`, `evidence_refs`, `source_status`; never render an internal ID) governs until ratification.

**Binding requirements of EV-GATE-02, exactly two:**

1. A ratified citation-surface specification (F3 product-owner decision).
2. IV.6 citation metrics re-baselined against that specification.

Nothing in R26, the gate register, or the interim IV.5 law mandates source-artifact content hashing. See §4 for the scope decision.

## 2. Traceability matrix (every closure criterion → authoritative requirement)

| Stage | Artifact | Requirement | Kind | Closure evidence | Verdict |
|-------|----------|-------------|------|------------------|---------|
| Original requirement | IV.5 FEASIBILITY_GATE.md R26 | Accepted provenance presentation contract (labels/links allowed per surface) | Original mandatory (F3) | `citation_gate_1/BOOK_V_CITATION_SURFACE_CONTRACT_V1.md` (OPTION B ratified) | PASS |
| Gate definition | IV.6 FEASIBILITY_GATE.md §4.1 `EV-GATE-02` | Ratified citation-surface spec; IV.6 citation metrics re-baselined | Original mandatory (F3) | `citation_gate_1/PRODUCT_OWNER_RATIFICATION_V1.md`; `citation_gate_1/CITATION_METRIC_BASELINE_V1.md` | PASS |
| Owner decision | `citation_gate_1/PRODUCT_OWNER_RATIFICATION_V1.md` | Product/UX ratified OPTION B — Expanded Evidence Card as the citation-presentation design | Subsequently ratified | Product-owner authorization recorded | PASS |
| Ratified spec | `citation_gate_1/BOOK_V_CITATION_SURFACE_CONTRACT_V1.md` | Field eligibility by depth (BEGINNER/OPERATOR/RESEARCHER); attribution rules; historical labeling; missing-evidence behavior; refusal presentation; accessibility; ordering/dedup; determinism; non-acceptance conditions; frozen integrity | Subsequently ratified | Spec text + ratification record | PASS |
| Metrics re-baseline | `citation_gate_1/CITATION_METRIC_BASELINE_V1.md` + `app/forge/ask_cerebus/evaluation/citation_surface.py` | Six additive citation-surface metrics (`citation_surface_*_v1`); denominator law; invariant; baseline and post-OPTION-B expectations; V1 metrics/fixtures/scoring frozen | Subsequently ratified | Additive code, V1 frozen | PASS |
| Implementation | `app/forge/book_v/presentation/{adapter,citation_policy,model}.py`; `app/forge/book_v/ui/components.py` | Per-response authorization surface; V2 policy; OPTION B depth rendering; safety projection | Implemented enhancement | `test_forge_book_v_citation_surface.py`, `test_forge_book_v_runtime_citation_authority.py`, `test_forge_book_v_ui.py`, `test_forge_book_v_presentation.py` | PASS |
| Authority consumption (BA-45/46/47) | `app/forge/ask_cerebus/answer/citation_authority.py`, `schema.py`, `service.py`; `book_v/presentation/citation_policy.py` | Per-citation authority sidecar consumed by Book V; fail-closed on absent current authority; canonical-vs-alias digest separation | Implemented enhancement | `test_forge_book_iv_citation_assurance_ba46/ba47.py`; `test_forge_book_iv_citation_authority_amendment.py` | PASS |
| Evaluation V4 | `book_iv/citation_authority_amendment_1/EVALUATION_V4_MEASUREMENT.json` + `measure_evaluation_v4.py` | Reproducible V4 measurement; no new evaluation version introduced | Implemented enhancement | Reproduced byte-identical (see EVALUATION_RECEIPT.md) | PASS |
| Frozen-source integrity | `tests/test_forge_book_v_runtime_citation_authority.py::test_bv_auth_frozen_upstream_integrity` | Book I–III and unrelated IV.5 byte-identical vs BA-44 baseline; only authorized files differ | Canonical hash guard | Green at final HEAD (2979 passed / 0 failed / 29 skipped) | PASS |

## 3. Capability separation (the five propositions)

EV-GATE-02 does not collapse these into one. Each is verified independently:

| Capability | Bound by EV-GATE-02? | Disposition |
|------------|----------------------|-------------|
| Source identity (`source_ref_id`) | Yes — R26 / Option B field eligibility | Implemented (BA-45/46) |
| Source attribution (`source_ref_type`, `source_status`, `generation`) | Yes — Option B OPERATOR/RESEARCHER fields | Implemented (BA-45/46) |
| Validated claim association (`supported_claim_ids`) | Yes — BA-45, within the citation surface | Implemented (BA-45) |
| Consumer exposure authorization (per-response `ReferenceSurface`; internal/protected tokens never rendered) | Yes — BA-44/45/46/47 | Implemented (BA-44/45/46/47) |
| Source-artifact byte integrity (a hash of the underlying artifact's bytes proving content integrity) | **No** — not in R26, Option B, or CITATION_METRIC_BASELINE_V1 | **Future dependency**; IV.2/IV.3 contract-owner decision; not a gate blocker |

A `sha256(source_ref_id)` digest is an *identifier binding*, not a content-integrity proof. Stated explicitly in `app/forge/ask_cerebus/answer/citation_authority.py` ("Provenance digest semantics"), `AMENDMENT_CONTRACT.md` §4, `citation_policy.py`, and `BOOK_V_HANDOFF.md` §4: the digest proves the annotation belongs to that identifier; it does not prove integrity, completeness or content of the underlying source artifact.

## 4. Scope decision: source-artifact content integrity

**Source-artifact content integrity does NOT belong to EV-GATE-02.** It is recorded as a separate future requirement.

Reasoning:

- R26 is F3 (owner decision): accepted provenance presentation contract — labels/links allowed per surface. No content-integrity obligation appears anywhere in R26.
- The ratified Option B contract specifies field eligibility by depth; it does not specify artifact byte hashing.
- CITATION_METRIC_BASELINE_V1 defines six additive surface metrics; none measures artifact integrity and none is keyed to artifact bytes.
- BA-46's earlier PARTIAL verdict on "complete expanded provenance" rested on the absence of a per-source content digest. BA-47 corrected that as a scope misreading: a non-binding capability was mistaken for a gate requirement, and §5 of the BA-46 directive prohibits reopening IV.2/IV.3 and prohibits making citation closure contingent on an unrelated future capability.

Consequently:

- EV-GATE-02's binding requirements are satisfied → **READY FOR OWNER CLOSURE** (product-owner confirmation still required; the gate is not self-closed).
- Per-source content-artifact hashing is recorded as a **future dependency** owned by the IV.2/IV.3 contract owner, to be taken up under a new contract decision — not as an EV-GATE-02 blocker.

## 5. What is not changed by this trace

No IV.2 or IV.3 file modified; no Evaluation V5 introduced (V4 remains final and reproducible); no routes, migrations, live providers, market feeds, commercial entitlement, Books VI–VIII, or production deployment; no Q5 or EV-001–EV-178 fixtures modified.
