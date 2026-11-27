# RATIFICATION_SUPPLEMENT — BA-45

Appends to the BA-41/42/43/44 evidence without rewriting any of it.

## 1. Commit ladder (append-only, fast-forward)

See the final report for the recorded SHAs. No amend, squash, rebase, reset or
force-push; the starting baseline
`fbf220a1f23e62814b11de95677746266d8db4ec` is preserved verbatim in history.

1. amendment contract and acceptance inventory
2. defect reproduction
3. authorized IV.5 implementation
4. Book V authority consumption
5. independent evaluation amendment
6. narrow hash-pin reconciliation
7. evidence and supplemental ratification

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

## 4. Evidence index

- `AMENDMENT_CONTRACT.md` — the versioned contract and its exact semantics
- `AUTHORITY_SOURCE_AUDIT.md` — where authority lives and why
- `COMPATIBILITY.md` — preserved identities and authorized behaviour changes
- `ACCEPTANCE.md` — 30 required items plus the negative controls
- `EVALUATION_EVIDENCE.md` — V3 defects, V4 corrections, measured results
- `EVALUATION_V4_MEASUREMENT.json` — machine-readable output
- `measure_evaluation_v4.py` — reproducible harness
- `HASH_PIN_AMENDMENT.md` — pins, original/amended digests, mutation checks
- `BOOK_V_HANDOFF.md` — consumer rules and remaining dependencies
