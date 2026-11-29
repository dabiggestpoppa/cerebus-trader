# GATE_REQUIREMENT_TRACE — EV-GATE-02 — BA-47 Workstream A

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** `EV-GATE-02` — IV.5 public citation presentation contract (R26 of IV.5)
**Owner:** Product/UX
**Directive:** GLX FORGE — BUILD AGENT #47, §5 Definitive EV-GATE-02 Scope Decision

## 1. Original authoritative requirement

Source: `implementation/forge/book_iv/bloc_iv_5/FEASIBILITY_GATE.md`, requirement R26:

| Req | Class | Owner | Closure evidence |
|-----|-------|-------|------------------|
| R26 | F3 | PROD + AC | Accepted provenance presentation contract (labels/links allowed per surface); A-26 covers typed rendering only until then |

Source: `implementation/forge/book_iv/bloc_iv_6/FEASIBILITY_GATE.md`, §4.1 gate register:

| Gate | Description | Class | Owner | Closure evidence | Status |
|------|-------------|-------|-------|------------------|--------|
| `EV-GATE-02` | IV.5 public citation presentation contract (R26 of IV.5) | F3 | Product/UX | ratified citation-surface spec; IV.6 citation metrics re-baselined on it | OPEN |

Binding requirements of EV-GATE-02, exactly two:

1. A ratified citation-surface specification (product-owner decision, F3).
2. IV.6 citation metrics re-baselined against that specification.

R26 is F3 — it requires an owner decision, not code; the interim IV.5 law
(typed provenance reference derived only from `source_ref_id`,
`source_ref_type`, `provenance_refs`, `evidence_refs`, `source_status`;
never render an internal ID) governs until ratification.

## 2. Traceability matrix

| Stage | Artifact | Content | Verdict |
|-------|----------|---------|---------|
| Requirement | IV.5 FEASIBILITY_GATE.md R26 | Accepted provenance presentation contract (labels/links allowed per surface) | Binding |
| Gate definition | IV.6 FEASIBILITY_GATE.md §4.1 `EV-GATE-02` | Ratified citation-surface spec + IV.6 citation metrics re-baselined | Binding |
| Owner decision | `implementation/forge/book_v/citation_gate_1/PRODUCT_OWNER_RATIFICATION_V1.md` | Product/UX ratified OPTION B — Expanded Evidence Card as the Book V citation-presentation design | PASS |
| Ratified spec | `implementation/forge/book_v/citation_gate_1/BOOK_V_CITATION_SURFACE_CONTRACT_V1.md` | Field eligibility by depth (BEGINNER/OPERATOR/RESEARCHER), attribution rules, historical labeling, missing-evidence behavior, refusal presentation, accessibility, ordering/dedup, determinism, non-acceptance conditions, frozen integrity | PASS |
| Ratification record | `implementation/forge/book_v/citation_gate_1/RATIFICATION_SUPPLEMENT_V1.md` §4 | Closure criteria: Option B approval PASS; spec ratified PASS; reference-field security audit PASS; IV.6 citation metrics re-baselined PASS; golden/negative controls PASS (26 tests); no protected reference to UI PASS; no IV.5 regression PASS; reproducible PASS | PASS |
| Metrics re-baseline | `implementation/forge/book_v/citation_gate_1/CITATION_METRIC_BASELINE_V1.md` | Six additive citation-surface metrics (`citation_surface_*_v1`), denominator law, invariant, baseline and post-OPTION-B expectations; additive code in `app/forge/ask_cerebus/evaluation/citation_surface.py`; V1 metrics/fixtures/scoring frozen | PASS |
| Implementation | `app/forge/book_v/presentation/adapter.py`, `citation_policy.py`, `ui/components.py`, `model.py` | Per-response authorization surface, V2 policy, OPTION B depth rendering, safety projection | PASS (tests: `test_forge_book_v_citation_surface.py`, `test_forge_book_v_runtime_citation_authority.py`, `test_forge_book_v_ui.py`) |
| Authority consumption (BA-45/BA-47) | `app/forge/ask_cerebus/answer/citation_authority.py`, `schema.py`, `service.py` | Per-citation authority sidecar consumed by Book V; provenance states truthful; downgrade protection (BA-47) | PASS |

## 3. Content-integrity distinction (kept separate)

| Concept | Meaning in this codebase | Bound by EV-GATE-02? |
|---------|-------------------------|----------------------|
| Source identity | `source_ref_id` — the public package reference a citation displays | Yes — R26 / Option B field eligibility |
| Source attribution | `source_ref_type`, `source_status`, `generation` — validated type/status/generation | Yes — Option B OPERATOR/RESEARCHER fields |
| Validated claim association | `supported_claim_ids` — validator-attested claim→source link (BA-45) | Yes — BA-45, within citation surface |
| Consumer exposure authorization | Per-response `ReferenceSurface`; internal/protected tokens never rendered | Yes — BA-44/BA-45/BA-47 |
| Source-artifact byte integrity | A hash of the underlying artifact's bytes proving content integrity | **No** — not required by R26, Option B, or the metrics baseline |

A digest of a source ID (`sha256(source_ref_id)`) is an *identifier binding*,
not a digest of the artifact's contents. This is stated explicitly in
`app/forge/ask_cerebus/answer/citation_authority.py` ("Provenance digest
semantics"), `AMENDMENT_CONTRACT.md` §4, and `BOOK_V_HANDOFF.md` §4:
the digest does not prove integrity, completeness or content of the underlying
source artifact, and nothing claims otherwise.

## 4. Source-artifact hashing: future dependency, not gate requirement

No binding requirement in R26, the Option B contract, or CITATION_METRIC_BASELINE_V1
mandates source-artifact content hashing for EV-GATE-02. BA-46's PARTIAL
verdict on "complete expanded provenance" rested on the absence of that
capability; §5 of the directive prohibits reopening IV.2 or IV.3 and prohibits
making citation closure contingent on an unrelated future capability.

Accordingly:

- EV-GATE-02's binding requirements are satisfied → **READY FOR OWNER CLOSURE**
  (product-owner confirmation still required; the gate is not self-closed).
- Per-source content-artifact hashing is recorded as a **future dependency**
  owned by the IV.2/IV.3 contract owner, to be taken up under a new contract
  decision — not as an EV-GATE-02 blocker.

## 5. What is NOT changed by this trace

No IV.2 or IV.3 file modified; no new evaluation version (V4 remains final and
reproducible); no routes, migrations, providers, entitlements, Books VI–VIII;
no production deployment.
