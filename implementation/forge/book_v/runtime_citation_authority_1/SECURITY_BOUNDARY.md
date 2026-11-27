# BA-44 — Book V Citation Security Boundary

## 1. Boundary shape

There is exactly one place where citation authority comes into existence: the
presentation adapter projecting a validated IV.5 answer.

```
ValidatedAnswer (IV.5, frozen)
        │
        │  answer_reference_surface(answer)          ← per-response surface
        ▼
authorize_citation(citation, surface)                ← policy V2 decision
        │
        │  decision.authorized only when the primary identity is declared,
        │  generation-consistent, and syntax-safe
        ▼
CitationAuthorization (sealed, minted here only)
        │
        ▼
BookVCitation(authorization=token)                  ← projection model
        │
        ▼
render_citation()  ──► HTML, or the unavailable state
```

Nothing else can mint a `CitationAuthorization`. `BookVCitation` remains a
publicly constructible frozen dataclass, but an instance without a valid minted
token is not authority, and the renderer treats it accordingly.

## 2. Proof carried by the projection

`CitationAuthorization` binds:

- `answer_id` — the response the authorization belongs to,
- `source_ref_id` — the primary reference authorized,
- `generation` — the generation authorized,
- `authorized_nested` — the exact nested elements authorized for this citation,
- `nested_omitted` — whether elements had to be withheld.

Construction requires a module-private seal, so `CitationAuthorization(...)`
raises `ValueError` for any caller. The renderer then re-verifies that the
token is a real instance, has a non-empty answer id, and agrees with the
citation's `source_ref_id` and `generation` before printing any field. A token
lifted from one citation and attached to another is therefore rejected.

## 3. Direct-caller behavior

| Caller action | Result |
| --- | --- |
| `render_citation(BookVCitation(source_ref_id="CL.XAU.GAME.001", …))` | `citation-unavailable` state; no reference, type, status, generation or nested provenance is printed |
| `render_citation(BookVCitation(source_ref_id="PKG.…"))` | same unavailable state; the internal identity is never printed |
| `render_citations((unproven, …))` | each unproven citation renders the unavailable state; the container is preserved |
| `render_interface_response(...)` on an adapter response | authorized citations render normally; nothing about the boundary changes |
| `BookVCitation(..., authorization=forged_token)` | `forged_token` cannot be constructed; a token from another citation fails the agreement check |
| `CitationAuthorization(...)` hand-built | `ValueError` |

Backward compatibility is retained where it cannot bypass security: the model
field is optional, adapter responses and `payload()` are unchanged, and the
OPTION B HTML for authorized citations is byte-identical. What is not retained
is the ability to render unproven content.

## 4. Honest limitation

Python cannot create a true capability boundary inside one interpreter: code
with full process access can import private names or patch modules. The
seal-plus-agreement check is the enforceable construction barrier for the
rendering path, it defeats every accidental and ordinary forgery path
(dataclass construction, `replace()`, token reuse, adapter bypass), and it is
paired with the renderer re-checking every displayed field. It is not a
defence against an attacker who can already execute arbitrary code in the
process, and this document does not claim otherwise.

## 5. Removed permissive path

`PresentationAdapter._safe_ref_array()` was inverted relative to its name and
docstring: it returned every element whose classification was **not**
`SAFE_AUTHORIZED`, i.e. it kept exactly the references the policy rejected. It
had no production caller (`_present_answer` used `_authorized_ref_array`).
BA-44 removed both helpers; the adapter now projects through
`authorize_citation()` only. `test_bv_auth_legacy_helper_corrected` asserts
neither helper exists and that a citation carrying internal, undeclared and
foreign elements projects only the authorized element.

## 6. Internal-surface defense in depth

`classify_reference()` performs the internal check first and returns
`INTERNAL_OR_PROTECTED` before any authorization question is asked, so a
declared internal identity is still refused:

- prefixes `PKG.`, `MFD.`, `CTX.`, `ROW.`, `ITEM.`, `ITEM:`, `ITEM_`
- UUID prefixes
- tokens `object_id`, `item_id`, `row_id`, `claim_id`, `evidence_id`,
  `table:`, `sql:`, `traceback`, `../`, `\`

`test_bv_auth_claim_id_and_evidence_id_rejected` proves `claim_id` and
`evidence_id` are refused even when the answer declares them.

## 7. Refusals remain refusals

The adapter never projects citations, numbers or sections for a
`GovernedAnswerRefusal`. `render_governed_refusal` emits the refusal structure
only; `test_bv_auth_six_refusal_codes_preserved` verifies all six IV.5 codes
still render as refusals and never as answers.

## 8. Guard change and justification

`tests/test_forge_market_data_provider_compatibility.py::
test_only_authorized_frozen_files_changed` pins the set of `app/forge` files a
Book V citation task may touch. BA-44 added two entries:

- `app/forge/book_v/presentation/model.py` — must carry the per-response
  authorization proof; a Book V-owned projection model, not an upstream
  contract.
- `app/forge/ask_cerebus/evaluation/citation_surface_v3.py` — the additive V3
  metric.

The guard's logic is unchanged: `changed <= BA43_AUTHORIZED`, so any path
outside the set — including every frozen upstream path — still fails. Mutation
detection is preserved; only the authorized set grew, with the justification
recorded inline in the guard.
