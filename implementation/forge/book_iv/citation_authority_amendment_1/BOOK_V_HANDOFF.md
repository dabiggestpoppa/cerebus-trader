# BOOK_V_HANDOFF — BA-45

## 1. What Book V receives now

`ValidatedAnswer.citation_authority` — one `CitationAuthority` per citation, with
the answer id it belongs to, the verified nested provenance and evidence, the
validated supporting evidence, and a truthful completeness state.

Book V no longer derives nested authority. `answer_reference_surface()` copies the
records whose `answer_id` matches the answer, and `authorize_citation()` consumes
them. The V2 derivation (`declared identities` + `self digest`) survives only for
DTOs that carry **no** sidecar at all.

## 2. Consumer rules (implemented and tested)

1. A sidecar record is authority only for its own `answer_id`. Records minted for
   another answer are dropped before any decision.
2. When a sidecar is present, a citation with no record is refused
   (`no_upstream_authority`). The citation list of a DTO is a claim about IV.5
   output, never a grant.
3. When a sidecar is present, its `source_ref_type`, `source_status` and
   `generation` must equal the citation's, and the citation's arrays must equal
   the record's. Any disagreement is a refusal, not a repair.
4. Every displayed field is bound into the minted `CitationAuthorization`:
   response identity, source identity, type, status, generation, and the exact
   provenance / evidence / supporting-evidence arrays.
5. The renderer re-checks all of the above against the enclosing response's
   `answer_id`, which `render_validated_answer` always supplies.
6. Completeness is reported, never assumed: `COMPLETE` → "expanded provenance
   verified"; `INCOMPLETE` → "expanded provenance incomplete"; `UNAVAILABLE` →
   "no expanded provenance available". A legacy answer makes no claim at all.

## 3. OPTION B, final field sets

- **BEGINNER** — source reference, generation.
- **OPERATOR** — + source type, source status.
- **RESEARCHER** — + verified provenance, verified supporting evidence,
  completeness indicator.

## 4. Honest limitations

- The seal remains an **in-process construction barrier**, not a capability
  boundary. It defeats dataclass construction, `replace()`, token reuse and
  adapter bypass; it does not defeat code that can execute inside the process.
- `citation_authority` is not serialized, so a JSON-only consumer sees no
  authority sidecar (see `COMPATIBILITY.md` §5).
- Support is validator-attested consistency, not semantic entailment
  (`AMENDMENT_CONTRACT.md` §3).
- The digest is an identifier binding, not a content-integrity proof
  (`AMENDMENT_CONTRACT.md` §4).

## 5. Remaining upstream dependencies

| Dependency | Status |
| --- | --- |
| IV.3 claim→evidence graph | Not required for this amendment and not created. IV.5 derives the association from the draft it admitted and validates it. |
| Per-source content digest (artifact integrity) | Absent. The current digest binds an identifier only. If content integrity is ever needed, it is an IV.3/IV.2 contract change with its own authorization. |
| IV.5 consumers outside Book V | Still see `CitationRef`'s nested arrays unchecked. BA-45 does not claim to protect them; bringing them under the boundary needs separate IV.5-scoped authorization. |
| BG-C | Remains **BLOCKED** independently of EV-GATE-02. |

## 6. What Book V must not do

Invent, expand or reinterpret upstream authority; recompute digests; treat package
membership as claim support; treat "no record" as permission; describe an
in-process seal as a cryptographic or process boundary.
