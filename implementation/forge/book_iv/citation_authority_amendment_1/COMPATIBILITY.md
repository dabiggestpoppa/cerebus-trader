# COMPATIBILITY — BA-45

## 1. Preserved exactly

| Item | Evidence |
| --- | --- |
| V1 answer payload | `ValidatedAnswer.payload()` key set unchanged; `citation_authority` deliberately absent (`test_ba45_legacy_v1_payload_compatibility`). |
| `CitationRef` shape | `payload()` keys unchanged; no field added to the DTO. |
| Answer identities | All 46 frozen Q5 `answer_id` values and outcomes reproduce (`test_ba45_original_answer_identity_preserved`). |
| `answer_id` derivation | `record.answer_id` untouched; authority is not an input to the digest. |
| Frozen Q5 serialized records | `FinalResponseRecord.payload()` untouched. |
| Six refusal codes and precedence | `test_ba45_six_refusal_codes_preserved`. |
| F-07a Option C | `test_ba45_f07a_semantics_preserved`. |
| Historical evaluation V1–V3 | Source unmodified; V3 still measures its own frozen populations. |
| OPTION B depth sets | `test_ba45_{beginner,operator,researcher}_depth` and the BA-44 driver. |
| IV.3, IV.4, IV.6, Book I–III | `git diff` against `fbf220a` is empty for every one of them. |

## 2. Additive surface

- New module `app/forge/ask_cerebus/answer/citation_authority.py`.
- One defaulted field on `ValidatedAnswer`; absent from serialization.
- `BookVCitation.supporting_evidence_refs` and `.provenance_status`, projected
  from upstream authority. The consumer payload gains those two keys on each
  citation; the citation object's existing keys are unchanged.
- `render_citation` / `render_citations` gain an optional `answer_id`.

## 3. Deliberate behavioural changes (authorized, documented)

1. **Response binding.** A citation authorization minted for answer A no longer
   renders inside answer B. Previously only non-emptiness was checked.
2. **Field binding.** Source type, source status and the exact nested arrays are
   now part of the authorization token; mutating any displayed field after
   projection renders the unavailable state instead of the mutated value.
3. **Upstream authority precedence.** When the answer carries a sidecar, a
   citation with no record in it is refused (`no_upstream_authority`) even though
   the citation list declares it. A citation can no longer declare its own
   authority.
4. **Researcher surface.** Adds verified supporting evidence and a truthful
   completeness indicator. Discovered by
   `test_ba45_researcher_depth`; this is the intended completion of OPTION B, not
   a regression.
5. **Legacy answers** (no sidecar) keep the BA-44 V2 derivation, and make no
   completeness claim. Recorded so "no indicator" is never read as "complete".

## 4. What was rejected as an approach

- Adding a new public answer payload version: unnecessary, and would force frozen
  record regeneration. Rejected.
- Replacing the IV.5 answer contract: out of scope and unnecessary.
- Regenerating historical goldens: never done. The identity checks above prove it.

## 5. Residual limitation

`citation_authority` is not serialized. A consumer that only reads JSON gets no
authority sidecar; it must read the DTO. That is a deliberate choice to keep the
frozen V1 payload byte-stable, and it is recorded here as a limitation rather than
presented as a feature.
