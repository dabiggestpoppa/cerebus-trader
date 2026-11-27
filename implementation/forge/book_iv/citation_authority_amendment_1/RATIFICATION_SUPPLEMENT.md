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
