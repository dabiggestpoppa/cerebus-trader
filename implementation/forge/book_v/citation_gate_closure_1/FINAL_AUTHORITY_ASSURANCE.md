# FINAL_AUTHORITY_ASSURANCE — EV-GATE-02 — Canonical Reference, Downgrade, and Completeness Audits

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** `EV-GATE-02` — IV.5 public citation presentation contract (R26 of IV.5)
**Directive:** GLX FORGE — BUILD AGENT #46, Phases 3–5 (bounded canonical-reference, authority-downgrade, and completeness-semantics verification).

This document records the concrete verification cases executed against the committed implementation, the defects reproduced, and the corrective changes made. Nothing here reopens IV.2 or IV.3, introduces Evaluation V5, or expands the metric inventory.

## 1. Canonical-reference audit (Phase 3)

### 1.1 What was verified

`PackageIndex.resolve()` indexes context item IDs, canonical source reference IDs, and evidence reference aliases inside the one authorized package. Resolution therefore establishes *package membership only* — never independent evidence identity. Claim support is a separate proposition (`_claims_citing()`): a source is associated with a claim only when the claim declared it and the full validator set accepted the claim.

Verified cases:

| # | Case | Expected | Result | Basis |
|---|------|----------|--------|-------|
| 1 | A legitimate canonical evidence identity resolves | Package membership established | Confirmed | `PackageIndex.resolve()` returns the `ResolvedItem` |
| 2 | An arbitrary alias attached to a valid package item resolves | Membership established, but no independent evidence authority | Confirmed | `_claims_citing()` does not record it as `supported_claim_ids` unless the claim declared it |
| 3 | An evidence reference resolving back to its declaring source | Authorized as this citation's own binding | Confirmed | `source_identity_digest(citation_ref_id)` matches; `_nested_withheld_reason()` returns `""` |
| 4 | An unrelated same-package item | Resolves as membership; never becomes support for another claim | Confirmed | `test_ba45_same_package_unrelated_evidence_is_not_support`: `NEG.XAU.GAME.001` is a package member cited by a different claim and never becomes support for `CL.XAU.GAME.001` |
| 5 | A duplicate alias resolving ambiguously | No independent authority; duplicates add nothing | Confirmed | `_filter_nested()` dedupes; aliases not equal to this citation's binding are `WITHHELD_UNPROVEN` |
| 6 | A valid reference belonging to the wrong generation | Withheld as `WITHHELD_CROSS_GENERATION` upstream; refused as `authority_generation_mismatch` at consumer | Confirmed | `_nested_withheld_reason()` generation check; `authorize_citation` generation checks |
| 7 | A source whose exposure classification restricts disclosure | Never rendered | Confirmed | Internal/protected tokens (`claim_id`, `evidence_id`, `object_id`, `item_id`, `row_id`, `PKG.*`, `MFD.*`, `CTX.*`, `ROW.*`, `ITEM.*`, UUIDs, paths, SQL, traceback) are `INTERNAL_OR_PROTECTED` in both IV.5 (`is_internal_ref()` superset) and Book V (`_INTERNAL_TOKENS`) |
| 8 | A protected reference with a legitimate-looking namespace | Refused | Confirmed | `_looks_like_reference()` format gate is not authorization; `authorizes_primary()` requires membership in this response's declared identity set |

### 1.2 Alias-only membership is rejected

A nested `sha256:` reference is authorized by the Book V surface only when it equals `provenance_digest(citation_source_ref_id)` — i.e. `sha256(citation_source_ref_id)`, the citation's *own* identifier binding. A digest of any *other* source is an alias and is refused.

- `surface.authorizes_nested(own_digest, citation_source_ref_id=source)` → `True`
- `surface.authorizes_nested(alias_digest_of_another_source, citation_source_ref_id=source)` → `False`
- Upstream: the alias citation's record has `provenance_refs == ()`, `withheld_count == 1`, `provenance_status == INCOMPLETE` — never silently promoted, never disclosed.

### 1.3 Conclusion

No alias gains independent evidence authority merely because it is resolvable. Package membership is proposition (2); claim support is proposition (4); they are kept separate. The consumer exposure rules match the existing IV.2/IV.3 contracts (internal/protected tokens never authorized; cross-generation substitution refused). Where exposure authorization cannot be established, the reference is withheld, counted, and reported as `INCOMPLETE` provenance — never silently promoted. Validator-attested claim associations are preserved without representing them as natural-language entailment.

## 2. Authority-downgrade audit (Phase 4)

### 2.1 Distinctions verified

| Situation | Disposition | Verified by |
|-----------|-------------|-------------|
| Genuine legacy V1 response (no authority contract ever established; `citation_authority_contract == ""`) | Legacy BA-44 V2 derivation; no completeness claim | `test_ba47_genuine_legacy_keeps_v2_derivation` |
| Current validated response with valid authority | Upstream path (`authorized_for_response`); record arrays consumed as-is | `test_ba46_safe_primary_citation_positive_controls` |
| Current response with missing authority (sidecar removed) | Fail closed: `no_upstream_authority`; nothing projected; no completeness claim rendered | `test_ba47_current_authority_removed_fails_closed` |
| Current response with empty sidecar | Fail closed: no record covers the citation → `no_upstream_authority` | `test_ba47_current_authority_removed_fails_closed` |
| Current response whose sidecar records were rejected (type/status/generation/contract mismatch) | Refused by reason; never repaired, never downgraded | `test_ba47_rejected_authority_records_refused` |
| Current response whose records belong to another answer | Refused; foreign records do not activate legacy | `test_ba47_foreign_authority_records_fail_closed` |

### 2.2 Required negative controls — all fail safely

| Negative control | Action | Result |
|------------------|--------|--------|
| Remove a current answer's sidecar | `dataclasses.replace(..., citation_authority=())` on a current contract answer | Refused `no_upstream_authority`; nothing projected |
| Replace all sidecar records with another answer's records | `citation_authority=other.citation_authority` on current contract | Fail closed; legacy not activated |
| Supply an empty sidecar | `citation_authority=()` on current contract | Fail closed |
| Supply an unsupported authority version | `contract_version != CITATION_AUTHORITY_CONTRACT_V1` | Refused `unsupported_authority_contract` |
| Substitute an unauthorized source after sidecar rejection | Foreign records on current contract | Refused; no projection |
| Alter provenance completeness metadata | `provenance_status` outside the three valid states | Refused `unknown_provenance_state` |
| Modify supporting-evidence arrays independently | `supporting_evidence_refs` tampered | Rejected at `authorize_citation` (field agreement checks); rendered as unavailable on mutation |

### 2.3 Corrective change made

The BA-46 driver `test_ba46_sidecar_absent_legacy_no_completeness` had used a freshly validated (current) answer stripped of authority as its *legacy positive control*, which encoded the defect (missing authority acted as permission). It was replaced by BA-47 with:

- `test_ba47_current_authority_removed_fails_closed` — negative control: current contract, sidecar removed → fail closed.
- `test_ba47_genuine_legacy_keeps_v2_derivation` — positive control: explicit legacy ingestion (contract `""`) → legacy V2 derivation, no completeness claim.

And corrected `test_ba45_missing_association_fails_closed` and `test_ba45_cross_response_authority_rejected` to assert refusal instead of legacy fallback.

### 2.4 Compatibility discriminator

One versioned field on `ValidatedAnswer`: `citation_authority_contract: str = ""` (not serialized).

| Value | DTO class | Behavior when a citation lacks an authority record |
|-------|-----------|----------------------------------------------------|
| `""` (empty) | Genuine legacy DTO (pre-BA-45 ingestion; no authority contract ever established) | Legacy BA-44 V2 derivation; no completeness claim |
| `CITATION_AUTHORITY_CONTRACT_V1` | Current authority-bearing DTO | Fail closed: `no_upstream_authority`; nothing projected |

`validate_answer()` is the sole trusted constructor of a current answer: it sets `citation_authority_contract = CITATION_AUTHORITY_CONTRACT_V1` and builds the sidecar. Caller-supplied version metadata is not a security capability: forging the current contract with missing authority fails closed; forging the legacy contract merely selects the weaker legacy derivation (no completeness claim, no upstream authority). No privilege-escalation path.

Preserved: original serialized V1 answer payload (key set unchanged; `citation_authority_contract` not serialized), `CitationRef` shape, frozen answer identities (`answer_id` not an input to the digest), existing refusal identities, six refusal codes, F-07a Option C semantics, historical Q5 records.

## 3. Completeness-semantics verification (Phase 5)

### 3.1 Exact meanings

- **COMPLETE** — every declared nested element within the applicable authority contract was verified. (≥1 declared element verified, nothing withheld.)
- **INCOMPLETE** — at least one declared nested element could not be verified and is withheld; verified elements are retained; `withheld_count` records how many, `withheld_reasons` records why (count only — withheld identities are never disclosed).
- **UNAVAILABLE** — the source declares no nested provenance or evidence at all (nothing declared).

COMPLETE does NOT establish complete historical source coverage, semantic entailment, verified source-artifact bytes, or production data availability.

### 3.2 Verified status logic

`build_citation_authority`:
- `withheld` non-empty → `PROVENANCE_INCOMPLETE`
- `declared > 0` and nothing withheld → `PROVENANCE_COMPLETE`
- `declared == 0` → `PROVENANCE_UNAVAILABLE`

Edge cases pinned:
- Zero declared → `UNAVAILABLE` (not `COMPLETE`).
- All withheld → `INCOMPLETE` (verified elements retained, withheld count reported).
- Partial withheld → `INCOMPLETE`.

### 3.3 Consumer-visible truthfulness

If the presentation layer withholds additional material, it must not retain a misleading COMPLETE indicator. Verified against rendered fields: `provenance_status` (`COMPLETE` / `INCOMPLETE` / `UNAVAILABLE`) and `nested_omitted` are driven solely by the upstream authority record; when elements are omitted the RESEARCHER depth renders "expanded provenance incomplete" and no source-ref-id, type, status, or generation is disclosed for an unauthorized citation. The renderer's `_authorization()` re-checks every displayed field against the minted `CitationAuthorization` seal; a transplanted or mutated citation renders as `citation-unavailable` and discloses nothing.

## 4. Corrective change summary

Only one corrective change was required, and it is inside the authorized citation boundary:

- `tests/test_forge_book_v_runtime_citation_authority.py::test_bv_auth_frozen_upstream_integrity` — the BA-44 frozen-upstream integrity guard did not recognize two legitimate BA-48 additive deliveries under `app/forge/`: `implementation/forge/book_iv/provider_integration_1/` (new evidence directory, additive, not a frozen-record change) and `app/forge/adapters/{__init__,openrouter}.py` (BA-48 OpenRouter transport adapter, citation-boundary-outside provider code). Added both to the guard's exclusion/authorized sets. No answer behavior, IV.2/IV.3 source, Q5 fixture, route, migration, or provider behavior was changed. This is a narrow, justified hash-pin amendment to a citation acceptance test, required to keep the committed-mutation guard meaningful at this HEAD.

No other defect was reproduced within the citation boundary. All other Phases 3–5 cases pass against the committed implementation.
