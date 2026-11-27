# BA-44 — Runtime Citation Authority Audit

Status: bounded corrective implementation, complete at the commit recorded in
`RATIFICATION_SUPPLEMENT.md`. Starting HEAD `869839cfbe91f38084d1cbbf898daeaeaa1aad55`
(CI run `45820043473`, both `test` and `postgres` SUCCESS).

## 1. What BA-43 actually authorized

BA-43 (`citation_policy.py`, `BOOK_V_CITATION_REFERENCE_POLICY_V1`) classified a
nested reference `SAFE_AUTHORIZED` when two conditions held:

1. the value matched a recognized namespace prefix (`CL.`, `EV.`, `MOD.`, …), and
2. the value was a member of `_RATIFIED_REFERENCE_SURFACE`.

That surface was built at *import time* by
`_load_ratified_reference_surface()`, which executed
`implementation/forge/book_iv/bloc_iv_5/fixtures/scenarios.py` and collected
every reference from all forty-six Q5 scenarios: every package item
`source_ref_id`, every `provenance_refs` / `evidence_refs` element, every draft
claim `source_refs`, every draft `citations` entry, and every numeric link.

The result was a **global corpus allowlist**. It answered "does this reference
exist somewhere in the ratified fixtures?", never "is this reference authorized
for the validated answer being presented?".

## 2. Defect reproduced

Phase 1 required proof of a cross-response authorization failure.

- Reference A: `TERM.REKEY` — declared by Q5 scenario 1.
- Reference B: `EV.XAU.GAME.002` — declared by Q5 scenario 5, not by scenario 1.
- Answer A: a validated answer that declares only Reference A.

Under V1, `classify_reference("EV.XAU.GAME.002")` returned `SAFE_AUTHORIZED`
because the value is in the global fixture surface and carries the `EV.`
prefix. Answer A could therefore display B as its own expanded provenance even
though no part of answer A's validated material refers to B. This is a
cross-response authorization failure: authority was inherited from an offline
corpus rather than from the response under presentation.

Reproduction is preserved as
`tests/test_forge_book_v_citation_authority_repro.py::
test_bv_auth_q5_global_membership_cross_response_defect`, which reproduces the
V1 rule inline (`_q5_global_membership`) to show both references are members,
then proves the corrected policy authorizes A and refuses B for answer A. The
same driver is part of the permanent acceptance set
(`tests/test_forge_book_v_runtime_citation_authority.py`, item 1).

A second consequence of the same defect: a legitimate *future* source
reference that is not in the Q5 corpus could never be authorized, and any
reference in the corpus was authorized for every answer. Authorization was
therefore both too broad (cross-response) and incorrectly narrow (corpus
bound).

## 3. Exact before / after behavior

| Situation | BA-43 (policy V1) | BA-44 (policy V2) |
| --- | --- | --- |
| Nested ref declared by this answer | rendered | rendered |
| Nested ref belonging only to another answer / fixture scenario | rendered (defect) | omitted, marked incomplete |
| Nested ref that is this citation's own provenance digest | rendered (global membership) | rendered (provenance digest bound to this citation's source) |
| Nested ref that is another source's digest | rendered (defect) | omitted |
| Prefix-correct but unauthorized (`CL.ATTACKER.001`) | omitted (BA-43 Phase 2) | omitted |
| Internal token (`PKG.`, `claim_id`, UUID, `table:`) | omitted | omitted, and also refused when declared |
| Primary citation of a foreign/internal identity | projected and rendered | citation not projected at all |
| Primary citation whose generation contradicts the answer | projected and rendered | citation not projected (`generation_not_authorized`) |
| Well-formed future reference declared by this answer | omitted (not in corpus) | rendered |
| No authorization surface available | n/a (global) | `UNKNOWN_AUTHORIZATION` (fail closed) |
| Hand-built `BookVCitation` given to `render_citation` | rendered if refs passed the global rule | renders "Citation unavailable", no identity disclosed |

## 4. Runtime authority source (after correction)

`answer_reference_surface(answer)` derives the authorization surface from the
single validated answer under presentation and nothing else:

- every `citations[].source_ref_id`,
- every `claims[].source_refs`,
- every `numbers[].source_ref_id`,
- `record.cited_refs` (the IV.5 validated citation list),
- for each identity, its provenance content digest
  `sha256(identity)` — a content binding, not an object identifier,
- for each identity referenced by a claim, the generations those claims declare.

A nested element is authorized only when it is one of those declared identities
(association within this response) or the provenance digest of the citation it
is attached to (association with that exact source). A primary reference is
authorized only when it is a declared identity. Both checks also pass through
the internal-surface classification first, which cannot be overridden by
declaration.

No fixture, corpus, provider, network, hidden context or global allowlist is
read. The Book V runtime no longer imports `implementation/forge/book_iv`, and
`tests/test_forge_book_v_runtime_citation_authority.py::
test_bv_auth_no_runtime_q5_fixture_import` proves it both by source scan and by
a clean-subprocess `sys.modules` probe.

## 5. Unknown-authorization handling

- The primary citation is the identity the answer itself asserts. If it is
  internal, malformed, or generation-inconsistent, the citation is not
  projected. Nothing is substituted for it.
- A nested element that cannot be proven to belong to this response and this
  source is omitted. The citation records `nested_omitted=True` on its
  authorization and the RESEARCHER-depth card renders
  `expanded provenance incomplete` in place of guessing provenance.
- Without a surface, every classification is `UNKNOWN_AUTHORIZATION`.
- No replacement reference, digest, or summary is ever invented.

## 6. Residual limitation (why the gate verdict is PARTIAL)

The IV.5 `CitationRef` DTO carries `provenance_refs` and `evidence_refs` but no
per-citation authorization record, no per-answer evidence manifest, and no
mapping from a citation to the package items that authorize each nested
element. Book V can therefore prove nested authority only through:

1. membership in the answer's own declared identity surface, or
2. the provenance digest of that citation's own source.

Package-level `evidence_refs` on other items (for example an evidence item that
supports the claim reference but is not itself cited by the answer) cannot be
proven to be part of this response. Under BA-44 they are omitted rather than
displayed on the strength of a corpus. The active UI is therefore safely
fail-closed, but complete expanded provenance requires an upstream IV.5
contract amendment. See `DEPENDENCY_HANDOFF.md`.

## 7. Files examined

- `app/forge/book_v/presentation/citation_policy.py` (rewritten, V2)
- `app/forge/book_v/presentation/adapter.py` (per-response projection)
- `app/forge/book_v/presentation/model.py` (authorization proof on the citation)
- `app/forge/book_v/ui/components.py` (renderer trust boundary)
- `app/forge/ask_cerebus/evaluation/citation_surface.py` (V2 preserved, explicit
  evaluation-only surface)
- `app/forge/ask_cerebus/evaluation/citation_surface_v3.py` (new, additive)
- `app/forge/ask_cerebus/answer/schema.py` (read only — `CitationRef`,
  `ValidatedAnswer`, `FinalResponseRecord`)
- `app/forge/ask_cerebus/answer/citations.py` (read only — provenance digest
  construction)
- `implementation/forge/book_iv/bloc_iv_5/fixtures/` (evaluation material only)
