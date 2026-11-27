# BA-44 — Dependency Handoff

## 1. What Book V can prove today

From a ratified IV.5 `ValidatedAnswer` alone, Book V can prove:

- the answer's own citation identities (`citations[].source_ref_id`,
  `record.cited_refs`),
- the identities its claims and numbers declare,
- the generation each claim declares for the identities it cites,
- the provenance content digest of each cited source (`sha256` of the identity,
  as produced by `app/forge/ask_cerebus/answer/citations.py`).

That is sufficient for: per-response primary authorization, per-response
generation consistency, per-citation provenance-digest authorization, and
element-by-element refusal of everything else.

## 2. What Book V cannot prove

`CitationRef.provenance_refs` / `evidence_refs` are copied verbatim from the
package item that produced the citation. The DTO carries no:

- per-citation authorization record or signed reference list,
- mapping from a nested reference to the package item, section or manifest entry
  that authorizes it,
- per-answer evidence manifest, so a supporting evidence item that is not
  itself cited cannot be shown to belong to this response,
- rule stating which evidence item supports which claim (only the claim's
  `source_refs` list exists).

Consequently, an evidence item that supports a cited claim but is not itself
cited by the answer is **omitted** from expanded provenance. Previously it was
displayed because it happened to exist in the global Q5 fixture corpus — which
is exactly the defect BA-44 removed.

## 3. Required upstream amendment (separate authorization)

To reach complete expanded provenance without corpus inheritance, IV.5 would
need to expose, per validated answer, something like:

- `authorized_evidence_refs: tuple[str, ...]` — the evidence identities the
  validator accepted as supporting this answer, and
- an association from each authorized evidence identity to the citation(s) or
  claim(s) it supports, and
- the authorization record/revision that established it.

That is an IV.5 contract change. It is **not** performed here: BA-44 is bounded
to Book V runtime authority, and IV.5 source is frozen for this task. Book V
would consume such a field additively: `answer_reference_surface()` would add
those identities, and nested authority would follow without any other change.

Until then the active UI is fail-closed: it shows the primary validated
citation and its own provenance digest, and marks `expanded provenance
incomplete` rather than displaying unproven material.

## 4. Other consumers

IV.5 consumers outside Book V (`CitationRef` users that are not the Book V
adapter/UI) continue to see the DTO's nested arrays unchecked. BA-44 does not
change them and does not claim they are protected. Bringing them under the same
boundary needs separate IV.5-scoped authorization.

## 5. Items explicitly not touched

- Book I, Book II, Book III, IV.1–IV.5 source and contracts.
- Original IV.6 oracle and scoring; V1 and V2 citation metrics.
- Q1–Q5 fixtures, EV-001–EV-178.
- Routes, migrations, provider configuration, commercial entitlement.
- No production UI deployment, provider integration, live market data, or
  Book VI/VII/VIII implementation.
