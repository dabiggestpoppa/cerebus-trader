# AUTHORITY_SOURCE_AUDIT — BA-45 Phase 2

Inventory of the actual implementations, and the precise answer to "which layer
can establish the evidence relationship".

## 1. What was inspected

| Layer | File | Relevant fact |
| --- | --- | --- |
| IV.2 retrieval | `app/forge/ask_cerebus/retrieval/bundle.py`, `service.py` | Produces `EvidenceRef` identities and `evidence_refs` on the bundle. No claim↔evidence edge. |
| IV.3 context | `app/forge/ask_cerebus/context/service.py`, `schema.py` | Flattens allowlisted facts into `ContextItem`s; `provenance_refs` / `evidence_refs` are copied from the retrieval refs. **No claim-to-evidence graph exists here.** |
| IV.4 draft | `app/forge/ask_cerebus/llm_gateway/draft.py` | The draft *proposes* `claims[].source_refs` and `citations[]`. A proposal is not authority. |
| IV.5 admission | `answer/admission.py` | Reconciles draft ↔ package ↔ manifest ↔ query plan; builds `PackageIndex`. This is the authorized-package boundary. |
| IV.5 claims | `answer/service.py::prepare_claims` | `PreparedClaim.sources` = the resolved package items of the claim's declared refs. |
| IV.5 validation | `answer/validators.py` | Nine validators; any finding vetoes the answer. They check citation resolution, status, layer, generation, numerics, metric family, freshness, leakage, assembly. |
| IV.5 citations | `answer/citations.py` | `collect()` resolves `draft.citations` against the index; `render()` copies `provenance_refs` / `evidence_refs` verbatim. **This is the BA-44 gap.** |
| IV.5 record | `answer/record.py` | `answer_id` is derived from the draft fingerprint and outcome — not from citations. |
| IV.6 evaluation | `evaluation/*` | Independent oracle and scoring; pins upstream blob identities. |
| Book V | `book_v/presentation/*`, `book_v/ui/*` | Presentation only; OPTION B depth field sets. |

## 2. The decisive finding

`PreparedClaim.sources` is a **validated** claim→source association. It is
produced only after the draft's proposed refs resolve inside the authorized
package, and it is only published if every validator passes. The layer that
validates the claim therefore possesses the evidence relationship.

Consequently the mission's premise — "Book V reconstructs evidence authority" —
was a **placement defect**: the relationship existed at IV.5 and was not exposed.

## 3. Inventory answers

1. **Sources in the authorized package** — `PackageIndex.items` (IV.3 items of
   the one package reconciled by admission).
2. **Sources admitted to the answer** — `collect(index, draft.citations)`.
3. **Evidence supporting each material claim** — `PreparedClaim.sources` filtered
   to `source_ref_type == "EVIDENCE"`.
4. **Validated associations** — only those of a claim that produced no finding in
   any validator; `validate_citations` vetoes unresolved or unsupporting cites.
5. **References approved for consumer exposure** — package members and the
   citation's own identity digest, minus internal/protected identities.
6. **Internal-only identities** — `item_id`, package/manifest/context identities,
   storage identities, `claim_id` / `evidence_id`.
7. **Associations that cannot currently be proven** — a nested reference that
   resolves to no package item and is not the self digest. Withheld, counted,
   reported as `INCOMPLETE`.

## 4. What the frozen corpus actually contains

Across all ten validated Q5 answer cases every cited item's `provenance_refs` is
exactly one `sha256:` self-digest and `evidence_refs` is empty. There is therefore
**no cross-item nested provenance in the ratified corpus at all**. The BA-44
"expanded provenance incomplete" state was, for this corpus, never triggered by
missing data — it was triggered by Book V's inability to prove membership.

This audit is why the amendment is small: it exposes what IV.5 already validated
and adds nothing to IV.3.

## 5. Explicit non-dependency

No new retrieval, provider call, entitlement grant or `GatewayDraft` metadata is
used as authority. No test fixture, global prefix or caller-supplied boolean
participates. IV.3 is **not** amended (§5 of the directive); the claim→evidence
edge is the validated one IV.5 derives from the draft it admitted.
