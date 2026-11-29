# CANONICAL_REFERENCE_ASSURANCE — BA-47 Workstream A

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Directive:** GLX FORGE — BUILD AGENT #47, §4 Bounded Canonical Reference Assurance

## 1. Scope and method

BA-46 changed one digest comparison inside
`ReferenceSurface.authorizes_nested`
(`app/forge/book_v/presentation/citation_policy.py`): a nested `sha256:`
reference is authorized only when it equals `provenance_digest(citation_source_ref_id)`
— i.e. `sha256(citation_source_ref_id)`, the citation's *own* identifier binding.
A digest of any other source is an alias and is refused.

That change corrected a demonstrated alias-authorization gap; it does not by
itself establish a broader canonical-reference requirement. This document
verifies the IV.5 canonical-reference surface concretely (`PackageIndex.resolve()`,
`_nested_withheld_reason()`, `_claims_citing()` in
`app/forge/ask_cerebus/answer/`) and implements only corrections justified by
demonstrated violations. No redesign of the resolution system.

Covered by `test_ba46_canonical_vs_alias_digest_upstream`,
`test_ba46_book_v_alias_digest_refused` and the new
`test_ba47_alias_only_membership_refused`, `test_ba47_restricted_exposure_refused`.

## 2. IV.5 canonical-reference surface — verification results

| Question | Finding | Basis |
|----------|---------|-------|
| Is a resolvable alias automatically a canonical evidence identity? | **No.** `index.resolve(value)` finds package membership only; membership never establishes independent evidence authority. | `PackageIndex.resolve()` resolves `item_id`, `source_ref_id` and evidence refs inside the one authorized package. `_claims_citing()` associates a source with claims only when the claim declared it and the full validator set accepted the claim. |
| Can a reference attached to an item establish its own independent evidence authority merely through alias indexing? | **No.** Package membership is proposition (2); claim support is proposition (4); they are kept separate. | `_claims_citing()` records `supported_claim_ids` only for validated claims; `NEG.XAU.GAME.001` is a package member cited by a different claim and never becomes support for `CL.XAU.GAME.001` (`test_ba45_same_package_unrelated_evidence_is_not_support`). |
| Do duplicate or ambiguous aliases grant disclosure authority? | **No.** A nested `sha256:` element is authorized only when it equals this citation's own binding; duplicates add nothing and aliases are withheld (`WITHHELD_UNPROVEN`). | `_nested_withheld_reason()` returns `WITHHELD_UNPROVEN` for any digest that is not `source_identity_digest(citation_ref_id)`. |
| Does same-package membership establish claim support? | **No.** Same package ≠ same claim; support requires the claim to have declared the source and the validators to have accepted it. | `_claims_citing()` matches `citation_ref_id in declared` or resolved source equality per claim. |
| Are consumer exposure restrictions respected? | **Yes.** Internal/protected tokens (`claim_id`, `evidence_id`, `object_id`, `item_id`, `row_id`, `PKG.*`, `MFD.*`, `CTX.*`, `ROW.*`, `ITEM.*`, UUIDs, paths, SQL, traceback) are never authorized for exposure, in IV.5 (`is_internal_ref()` superset) and Book V (`_INTERNAL_TOKENS`, `_PROTECTED_TOKENS`). | `test_ba45_internal_nested_provenance_rejected`, `test_ba45_protected_evidence_exposure_rejected`, `test_ba47_restricted_exposure_refused`. |
| Does supporting evidence preserve the authorized generation? | **Yes.** Cross-generation substitution is withheld upstream (`WITHHELD_CROSS_GENERATION`) and refused at the consumer (`generation_not_authorized` / `authority_generation_mismatch`). | `_nested_withheld_reason()` generation check; `authorize_citation` generation checks. |
| Can withholding additional material leave a misleading COMPLETE state? | **No.** Completeness states are pinned: `UNAVAILABLE` when nothing declared; `INCOMPLETE` when any declared element is withheld (verified elements retained, withheld count reported); `COMPLETE` only when ≥1 declared element verified and nothing withheld. Withheld identities are never disclosed. | `build_citation_authority` status logic; `test_ba46_provenance_completeness_*`; `test_ba45_provenance_completeness_indicator`. |

## 3. Withholding rule

When a canonical relationship cannot be established for a nested reference
(resolves to no package item and is not this source's own identifier binding,
or is internal/protected, or is cross-generation), the element is withheld,
counted in `withheld_count` with a reason code, and the citation's provenance
is reported `INCOMPLETE` (or the citation is refused at the primary level when
the primary reference itself is not authorized). Upstream evidence is never
invented.

## 4. Demonstration (alias control)

```text
source = CL.XAU.GAME.001
own binding  = sha256(source)           -> authorized as this citation's nested provenance
alias        = sha256(TERM.REKEY)       -> another source's digest; withheld, WITHHELD_UNPROVEN
```

`surface.authorizes_nested(own, citation_source_ref_id=source)` is `True`;
`surface.authorizes_nested(alias, citation_source_ref_id=source)` is `False`.
Upstream: the alias citation's record has `provenance_refs == ()`,
`withheld_count == 1`, `provenance_status == INCOMPLETE` — never silently
promoted, never disclosed.

## 5. Conclusion

The BA-46 `authorizes_nested` correction stands: a cross-identity digest
(alias) is withheld upstream and refused at the consumer, matching IV.5's
already-canonical `_nested_withheld_reason`. No broader redesign is required;
every demonstrated violation is corrected, and everything else continues to be
withheld rather than disclosed.
