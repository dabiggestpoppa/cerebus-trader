# RATIFICATION_SUPPLEMENT — BA-45

Appends to the BA-41/42/43/44 evidence without rewriting any of it.

## 1. Commit ladder (append-only, fast-forward)

No amend, squash, rebase, reset or force-push. The starting baseline
`fbf220a1f23e62814b11de95677746266d8db4ec` is preserved verbatim in history; the
push was fast-forward `fbf220a..606e38f`.

| # | SHA | Subject |
| --- | --- | --- |
| 1 | `ceae373016a0564963af4731b6077e5114162de3` | amendment contract and acceptance inventory |
| 2 | `bc73306f64edc6e65b66c59d5577fbd41503c769` | IV.5 per-citation authority + pin reconciliation |
| 3 | `895faca6a6bee6ddf246ecc82b4dd27154a6446c` | V3 defect reproduction + corrected V4 metric |
| 4 | `6d460fa0e94361a1fecc35248f2d3ab1aa52b72c` | Book V authority consumption and response binding |
| 5 | `02c5fdfa96fe52057aa3e2a34d93284b349718a1` | acceptance drivers + hash-pin record |
| 6 | `8a1f83e48b5e568227ed05375b1cb3eb596322f5` | evaluation V4 evidence and harness |
| 7 | `7a326b671dff43f2344e0f785391581db7d3afcc` | Book V handoff and this supplement |
| 8 | `471394a8ac5adac5b826f5c3d60470bff2cfd576` | scope the frozen Book IV probe to existing records |
| 9 | `606e38fe4268ce62c9355e4cac3c13960af13fc0` | prove frozen integrity without the baseline commit |

### Deviations from the prescribed order, stated plainly

1. **IV.5 landed before the defect reproduction (steps 2↔3).** The reproduction
drivers assert both the V3 defect and its V4 correction, and V4's consumption
boundary imports the IV.5 contract, so the contract had to exist first. The
reproduction still demonstrates each defect against the unchanged V3.
2. **The hash-pin reconciliation travelled with the source change (in step 2),
not as its own step 6.** Separating them would have left at least one commit
failing `test_x006`; a pin belongs with the source it pins. The reconciliation
is nevertheless documented narrowly in `HASH_PIN_AMENDMENT.md`.
3. **Two corrective commits (8, 9) follow the evidence commit.** Both are test
only. Commit 8 was a path-scope error in a probe I wrote (the new evidence
directory counted as frozen Book IV material). Commit 9 fixes a real CI-only
defect: the probe diffed against the baseline commit, which a shallow CI clone
does not contain, so it was green locally and red in CI.

CI at commit 9: run **46035510312**, `test` success (job 140629787164), `postgres`
success (job 140629787526). The run for the final commit is recorded in the
delivery report rather than here, because recording it here would change the
commit under test.

## 2. EV-GATE-02

| Dimension | Verdict | Basis |
| --- | --- | --- |
| Option B specification | PASS | BEGINNER/OPERATOR/RESEARCHER sets unchanged in shape and grown only by the ratified support and completeness fields |
| Public citation authority | PASS | Per-citation authority published by the validating layer; consumers stop deriving it |
| Supporting-evidence association | PASS | `supported_claim_ids` + `supporting_evidence_refs`, both validator-attested; unrelated same-package and cross-response evidence refused |
| Cross-response isolation | PASS | Authority is bound to one `answer_id`; transplant renders unavailable |
| Correct generation | PASS | Cross-generation substitution dropped upstream and refused at the consumer |
| Complete expanded provenance | PARTIAL | Complete *where the package declares verifiable nested material*; the ratified corpus declares only self-digests, and there is no per-source content digest |
| Truthful incompleteness | PASS | Three states, withheld counts, no identity disclosure |
| Independent evaluation integrity | PASS | V4 separates oracle from HTML observation and reports every unit |
| Historical compatibility | PASS | 46/46 identities, V1 payload, six codes, F-07a |
| Frozen-source integrity | PASS | Baseline-diff and digest pins, committed-mutation check |
| Full regression | recorded in the final report | measured, not predicted |
| Final-head CI | recorded in the final report | `test` and `postgres` must both be SUCCESS |

**Verdict: PARTIAL — safely implemented, one dimension still upstream-limited.**
The blocker is no longer a Book V defect and no longer a citation-authority defect.
It is the absence of a per-source **content** digest (and, for genuinely
cross-item evidence, of any nested material in the ratified corpus). Recommending
another Book V repair would be wrong; the next decision belongs to the IV.2/IV.3
contract owner.

PARTIAL is not production readiness. BG-C stays **BLOCKED**. BG-A and BG-B are
unchanged: no deployment, route, migration, provider, entitlement or Book
VI/VII/VIII work.

## 3. Residual risks

1. In-process seal, not a capability boundary (documented, not overclaimed).
2. Authority sidecar is not serialized.
3. Support is validator-attested consistency, not entailment.
4. IV.5 consumers outside Book V remain unprotected.
5. Legacy DTOs keep the V2 derivation and make no completeness claim.

## 4. Self-corrections recorded

- The first CI run (46035174546, head `471394a`) failed both jobs: the frozen
integrity probe required the baseline commit. The fix records baseline tree
identities, so a shallow clone proves the same equality. A genuine shallow clone
(`--depth 1` over `file://`, baseline commit absent) now runs the probe green.
- Mutation verification was run in a throwaway clone and removed; the committed
mutation fails the pin assertion as required.

## 5. Evidence index

- `AMENDMENT_CONTRACT.md` — the versioned contract and its exact semantics
- `AUTHORITY_SOURCE_AUDIT.md` — where authority lives and why
- `COMPATIBILITY.md` — preserved identities and authorized behaviour changes
- `ACCEPTANCE.md` — 30 required items plus the negative controls
- `EVALUATION_EVIDENCE.md` — V3 defects, V4 corrections, measured results
- `EVALUATION_V4_MEASUREMENT.json` — machine-readable output
- `measure_evaluation_v4.py` — reproducible harness
- `HASH_PIN_AMENDMENT.md` — pins, original/amended digests, mutation checks
- `BOOK_V_HANDOFF.md` — consumer rules and remaining dependencies

---

## 6. BA-46 — Final Citation Assurance & Scope Reconciliation

Reconciles the original EV-GATE-02 requirements against the BA-45 delivery,
locks the remaining scope questions, and issues the definitive gate exit
verdict. No IV.2 or IV.3 file was reopened; no new evaluation version was
introduced (V4 is reproducible and final).

### 6.1 Original EV-GATE-02 requirement reconciliation

| Dimension | BA-45 state | BA-46 action | Final verdict |
| --- | --- | --- | --- |
| Option B specification | PASS | unchanged | PASS |
| Public citation authority | PASS | unchanged | PASS |
| Supporting-evidence association | PASS | unchanged | PASS |
| Cross-response isolation | PASS | alias gap closed (below) | PASS |
| Correct generation | PASS | unchanged | PASS |
| Complete expanded provenance | PARTIAL | no per-source content digest can be added without reopening IV.2/IV.3, which is prohibited; stands as a deliberate, documented limitation | PARTIAL |
| Truthful incompleteness | PASS | completeness edge cases pinned (below) | PASS |
| Independent evaluation integrity | PASS | V4 reproducibility confirmed (below) | PASS |
| Historical compatibility | PASS | unchanged | PASS |
| Frozen-source integrity | PASS | `citation_policy.py` change is in the already-authorized file set; IV.5 pins unchanged | PASS |
| Full regression | measured | 2,915 passed / 0 failed / 29 skipped at final HEAD | PASS |
| Final-head CI | pending | `test` and `postgres` must both be SUCCESS at final HEAD | recorded below |

**Definitive gate exit verdict: PARTIAL.** Eleven of twelve dimensions PASS.
"Complete expanded provenance" is PARTIAL because the ratified corpus declares
only per-source self-digests (`sha256(source_ref_id)`), which bind an identifier
but do not prove the content integrity of the underlying source artifact. That
gap cannot be closed inside Book V and must not be closed by reopening IV.2 or
IV.3 (both prohibited by BA-46). It is an IV.2/IV.3 contract-owner decision.

PARTIAL is not production readiness. **BG-C stays BLOCKED.** BG-A and BG-B are
unchanged.

### 6.2 Canonical reference versus alias authorization

A nested provenance element that is a `sha256:` digest is authorized only when
it is the *citation's own* identifier binding — `sha256(citation_source_ref_id)`
— never another source's digest. `ReferenceSurface.authorizes_nested` in
`app/forge/book_v/presentation/citation_policy.py` was corrected accordingly:
a cross-identity digest (alias) is now withheld upstream and refused at the
consumer, matching IV.5's already-canonical `_nested_withheld_reason`. Declared
identities remain authorized as nested elements; only the digest branch is
citation-scoped. Covered by `test_ba46_canonical_vs_alias_digest_upstream` and
`test_ba46_book_v_alias_digest_refused`.

### 6.3 Legacy authority downgrade protection

A `ValidatedAnswer` that carries the BA-45 sidecar uses the upstream
`authorized_for_response` path for every cited source and never falls back to
the legacy V2 derivation. An answer without a sidecar takes the legacy path and
makes no completeness claim (`provenance_status == ""`, empty supporting
evidence) — an honest downgrade, never a false upgrade. A citation the sidecar
has no record for is refused (`no_upstream_authority`), not silently downgraded.
Covered by `test_ba46_sidecar_present_never_legacy`,
`test_ba46_sidecar_absent_legacy_no_completeness` and
`test_ba46_sidecar_citation_not_recorded_is_refused_not_downgraded`.

### 6.4 Provenance completeness semantics

The three states are pinned: `UNAVAILABLE` when nothing is declared (not
`COMPLETE`); `INCOMPLETE` when declared elements are withheld, with the
verified elements retained and a withheld count reported; `COMPLETE` only when
at least one declared element is verified and nothing is withheld. Support is
validator-attested consistency, never entailment. Covered by
`test_ba46_provenance_completeness_zero_declared_is_unavailable`,
`test_ba46_provenance_completeness_all_withheld_is_incomplete` and
`test_ba46_provenance_completeness_partial_withheld_is_incomplete`.

### 6.5 Evaluation V4 reproducibility

`measure_evaluation_v4.py` reproduces `EVALUATION_V4_MEASUREMENT.json` exactly
(25 declared / 24 observed cases, coverage 24/25 with one deliberate
`MISSING_OBSERVATION`). The alias fix in §6.2 changes no Q5 or AUTH-population
output, so the recorded measurement stands. Covered by
`test_ba46_evaluation_v4_reproducible`. No V5 or any other new evaluation
version is introduced.

### 6.6 Operational integration handoff

**Consumer contract (Book V presentation).** The renderer accepts only a
minted `CitationAuthorization` (private seal), bound to one `answer_id` and to
the exact displayed fields (source identity, type, status, generation and the
exact nested arrays). A transplanted or mutated citation renders as
`citation-unavailable` and discloses nothing. `render_citation` and
`render_citations` require `answer_id` on the real path.

**Authoritative fields exposed to operations.** `provenance_status`
(`COMPLETE` / `INCOMPLETE` / `UNAVAILABLE`), `withheld_count` (count only,
never the withheld identities), `supported_claim_ids`,
`supporting_evidence_refs`, `source_ref_type`, `source_status`, `generation`.
The raw `citation_authority` sidecar and `CITATION_AUTHORITY_CONTRACT_V1` seal
are **not** serialized into the consumer payload.

**Legacy DTOs.** Answers without a sidecar keep the pre-BA-45 V2 derivation and
claim no completeness; consumers must treat an empty sidecar as "no authority
record supplied," not as authority.

**Refusals.** All six IV.5 refusal codes and F-07a Option C semantics are
unchanged; refusals never render as answers.

**What operations must not do.** Do not treat package membership as claim
support, do not treat a digest as content integrity, do not transplant
authority between answers, and do not reopen IV.2/IV.3 to close the content
digest gap without a new contract decision.

### 6.7 Final-head CI evidence

Recorded in the BA-46 delivery report: final HEAD SHA, regression result, and
the `test` and `postgres` job conclusions at that exact HEAD. BG-C remains
BLOCKED pending the IV.2/IV.3 content-digest contract decision.
