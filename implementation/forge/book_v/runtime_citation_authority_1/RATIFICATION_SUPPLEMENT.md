# BA-44 — Ratification Supplement

Appends to BA-41/BA-42/BA-43 evidence without rewriting it.

## 1. Commit ladder (append-only, fast-forward)

| Step | SHA | Subject |
| --- | --- | --- |
| Starting HEAD | `869839cfbe91f38084d1cbbf898daeaeaa1aad55` | BA-43 Phase 2 membership-based reference authorization |
| 1 | `32b7778a11cd060cc3381b0627a400444769ce1d` | BA-44 reproduction drivers |
| 2 | `0e040eedf3b8160cceb80a4d91ba153fc47583fe` | per-response citation authorization policy V2 |
| 3 | `02fa3dddcc4f7cb7e34ef80e554e3c8eb8b37d7b` | renderer trust boundary, inverted helper removed |
| 4 | `f66de9be8081553543b9e7ac3f53fcb89b6976e3` | additive evaluation V3 |
| 5 | `4dfa97d5353a1b8111149942a247c0919898b68a` | acceptance drivers and evidence package |
| 6 | this commit | supplemental ratification |

No amend, squash, rebase, reset or force-push. The starting SHA and all BA-43
history are preserved verbatim; commit 5 removes only the temporary
reproduction file introduced in commit 1, whose driver lives permanently in the
acceptance file.

## 2. Gate verdict — EV-GATE-02

**PARTIAL.** EV-GATE-02 remains OPEN; the owner closure decision is not
auto-closed.

| Dimension | Verdict | Basis |
| --- | --- | --- |
| Per-response security | PASS | Authorization derives only from the validated answer under presentation; cross-response, cross-generation and corpus-membership authorization are refused; the direct renderer fails closed with no identity disclosure |
| Evaluation integrity | PASS | V3 separates an independent oracle from observed execution, reports per-measure denominators, refuses automatic success on missing evidence, and preserves V1/V2 |
| Expanded-provenance completeness | PARTIAL (blocked upstream) | IV.5 `CitationRef` carries no per-citation authorization record, no per-answer evidence association and no claim↔evidence mapping, so cross-item evidence cannot be proven to belong to this response and is omitted with a truthful "expanded provenance incomplete" state |
| Hosted CI at final HEAD | recorded after push | `test` and `postgres` must both be SUCCESS for the final SHA |
| Owner closure | PENDING | requires explicit product-owner confirmation |

PARTIAL is not production readiness. The active UI is safely fail-closed; it is
not showing complete expanded provenance.

## 3. Board state

- BG-A: unchanged — no production UI deployment, no route, migration, provider
  or entitlement change in this task.
- BG-B: unchanged — no Book VI/VII/VIII work, no live market data, no provider
  integration.
- BG-C: **BLOCKED** (unchanged). Complete expanded provenance requires the IV.5
  contract amendment described in `DEPENDENCY_HANDOFF.md`, under separate
  authorization.

## 4. Residual risks recorded

1. Upstream DTO insufficiency (above) — mitigated by fail-closed omission, not
   resolved.
2. IV.5 consumers outside the Book V adapter/UI still see unchecked nested
   arrays. BA-44 does not claim to protect them.
3. The authorization seal is an in-process construction barrier, not a
   capability boundary; code that can execute inside the process can bypass it.
   Every ordinary forgery path (dataclass construction, `replace()`, token
   reuse, adapter bypass) is refused and tested.
4. A citation whose identity is declared but whose generation conflicts with a
   claim generation is dropped entirely rather than displayed with a repaired
   generation — a deliberate fail-closed choice, recorded so it is not mistaken
   for data loss.

## 5. Evidence index

- `RUNTIME_AUTHORIZATION_AUDIT.md` — defect, before/after, runtime authority source
- `SECURITY_BOUNDARY.md` — trust boundary, direct-caller behavior, guard justification
- `EVALUATION_V3.md` — oracle independence, denominators, measured results
- `EVALUATION_V3_MEASUREMENT.json` — machine-readable measured output
- `measure_evaluation_v3.py` — reproducible measurement harness
- `ACCEPTANCE.md` — exact twenty-four-item inventory and updated historical drivers
- `DEPENDENCY_HANDOFF.md` — upstream amendment requirement

## 6. Measured results

- Full repository regression: 2,865 passed / 0 failed / 29 skipped
  (starting baseline 2,841 / 0 / 29; +24 drivers).
- Evaluation V3 on the ratified corpus: resolution 15/15, support 15/15,
  joint 15/15, presentation 15/15, safety 15/15, generation 15/15, false
  refusal 0/10.
- Canonical hash guards, frozen Book I–IV integrity, IV.5/IV.6 suites, BA-38/39/40
  Book V suites and the BA-42/BA-43 citation suites all green.

## 7. Institutional law applied

- Authorization belongs to the specific response and its authorized evidence
  context — not to a globally recognized identifier, a test fixture or a naming
  convention. Implemented as `answer_reference_surface()` +
  `authorize_citation()` and proven by the cross-response drivers.
- Evaluation compares observed behavior with an independent expectation rather
  than grading a claim against itself. Implemented as `GroundTruthCase` versus
  `ObservedCitationResult` with separate construction paths.
