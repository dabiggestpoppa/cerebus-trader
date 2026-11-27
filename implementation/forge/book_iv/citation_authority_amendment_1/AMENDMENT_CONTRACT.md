# AMENDMENT_CONTRACT — `CITATION_AUTHORITY_CONTRACT_V1`

Book IV.5 citation authority amendment 1 (BA-45). Additive and versioned.

## 1. Shape

One record per citation of one validated answer:

| Field | Meaning |
| --- | --- |
| `answer_id` | The response this authority belongs to. Never transplantable. |
| `source_ref_id` | The public source identity the citation exposes. |
| `source_ref_type`, `source_status` | The validated type and status of that source. |
| `generation` | The validated generation. |
| `supported_claim_ids` | Validated claims whose declared sources include this source. |
| `provenance_refs` | Verified nested provenance identities, in verified order. |
| `evidence_refs` | Verified nested evidence identities, in verified order. |
| `supporting_evidence_refs` | EVIDENCE-typed package items the same claims cited; may be uncited by the answer. |
| `provenance_status` | `COMPLETE` \| `INCOMPLETE` \| `UNAVAILABLE`. |
| `withheld_count`, `withheld_reasons` | How many nested elements were refused and why. Identities are never disclosed. |
| `contract_version` | `CITATION_AUTHORITY_CONTRACT_V1`. |

Attached to `ValidatedAnswer` as `citation_authority` (default empty tuple).
**Not** part of `payload()`, so the ratified V1 payload, the derived `answer_id`
and every frozen Q5 record hash are byte-identical.

## 2. The five propositions, kept apart

The contract exists because these are not one question:

1. *Exists* — a non-empty reference string.
2. *Belongs to the authorized package* — `PackageIndex.resolve()` finds it.
3. *Authorized for this response* — the citation belongs to the answer under
   validation, and IV.5 admission already reconciled draft, package, manifest and
   query plan identities.
4. *Supports this exact claim* — the claim declared the source and the complete
   validator set accepted the claim. Recorded only as `supported_claim_ids`.
5. *Approved for consumer exposure* — not an internal or protected identity, and
   either a package member or this source's own identity digest.

(2) never implies (4): `test_ba45_same_package_unrelated_evidence_is_not_support`
shows a package member cited by another claim staying out of this claim's
support. (4) never implies (5): support is recorded, and exposure is decided
separately by the same builder.

## 3. Support semantics — stated exactly

`supported_claim_ids` is the association IV.5 validated, not a semantic
entailment proof. What the validators establish for each listed claim:

- the citation resolves inside the package (`CITATION_UNRESOLVED` otherwise),
- the claim's epistemic label matches its sources (`STATUS_LAUNDERING`),
- the claim's layer matches its sources (`LAYER_LAUNDERING`),
- the claim's generation matches its sources (`GENERATION_LAUNDERING`),
- stated numbers equal authorized values and units (`NUMERIC_*`),
- the asserted metric family matches the statistic (`METRIC_SUBSTITUTION`),
- non-current evidence is not presented as current, and untrusted text is quoted.

That is a validator-attested consistency relationship. The contract does not claim
the validator proves natural-language entailment, and no downstream consumer may
describe it as if it did.

## 4. Provenance digest semantics

A nested `sha256:<hex>` is the ratified **identifier binding**: it equals
`sha256(source_ref_id)` of the source it annotates. IV.5 verifies it, which is why
consumers no longer recompute it. It does **not** prove the integrity,
completeness or content of the underlying artifact. The wording in
`citation_authority.py` and `test_ba45_identity_digest_semantics_preserved` hold
this line.

## 5. Completeness states

- `COMPLETE` — every declared nested element was verified.
- `INCOMPLETE` — at least one was refused; `withheld_count` records how many and a
  reason code records why, without disclosing which.
- `UNAVAILABLE` — the source declares no nested provenance or evidence at all.

An empty sidecar is **not** authority. Consumers must treat "no record" as
"nothing proven", never as "everything permitted".

## 6. What the amendment does not change

Answer contract, answer schema, validator set, validator order, the six refusal
codes and their precedence, F-07a Option C, `CitationRef` shape, IV.3, IV.4,
IV.6, Book V OPTION B field sets.
