# AUTHORITY_DOWNGRADE_REPAIR — BA-47 Workstream A

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `7fb65241c70d9769b18d9d204596a2ae73dde677` (BA-46 final HEAD, CI-green)
**Directive:** GLX FORGE — BUILD AGENT #47, Workstream A

## 1. Reproduced defect (F47-01)

Against the unchanged BA-46 source, the driver `test_ba46_sidecar_absent_legacy_no_completeness`
performed these steps:

1. Generate a current validated answer (`validate_answer` over Q5-05 — this answer
   carries the BA-45 `CITATION_AUTHORITY_CONTRACT_V1` sidecar).
2. Remove its authority sidecar using `dataclasses.replace(..., citation_authority=())`.
3. Present the resulting DTO through `answer_reference_surface` / `authorize_citation`.
4. Observe: citations remain authorized, reason `authorized_for_response_legacy`,
   `provenance_status == ""` — the answer took the legacy V2 path.
5. Replace every authority record with records belonging to another answer
   (`test_ba45_cross_response_authority_rejected`, pre-repair behavior): filtering
   the invalid (foreign-answer) records produced an empty surface that activated
   legacy authorization, and the citation was projected with no support.

Actual behavior: a current answer with absent authority silently degraded to the
legacy V2 derivation and rendered citations as if they were authorized. Missing
authority acted as permission — a direct violation of BA-46's downgrade
protection and of the institutional law "missing authority is not permission".

## 2. Compatibility discriminator

Smallest versioned mechanism added: one field on `ValidatedAnswer`

```
citation_authority_contract: str = ""
```

Semantics:

| Value | DTO class | Behavior when a citation lacks an authority record |
|-------|-----------|----------------------------------------------------|
| `""` (empty) | Genuine legacy DTO (no authority contract ever established; pre-BA-45 ingestion) | Legacy BA-44 V2 derivation; no completeness claim |
| `CITATION_AUTHORITY_CONTRACT_V1` | Current authority-bearing DTO | Fail closed: `no_upstream_authority`, nothing projected |

Within the current class the surface further distinguishes:

| Situation | Disposition |
|-----------|-------------|
| Record present, fields agree with the citation | Authorized, upstream path (`authorized_for_response`) |
| Record present, type/status/generation/contract mismatch | Refused (`authority_type_mismatch`, `authority_status_mismatch`, `authority_generation_mismatch`, `unsupported_authority_contract`) — never repaired |
| Current contract, record absent (sidecar removed, empty, stripped, or malformed) | Refused `no_upstream_authority` — fail closed, never legacy |

The field is plumbed into `ReferenceSurface.authority_contract` via
`answer_reference_surface`, and `authorize_citation` fails closed whenever
`surface.authority_contract == CITATION_AUTHORITY_CONTRACT_V1` and no record
covers the citation. `validate_answer` is the only construction path that sets
the current contract.

## 3. Required invariant (enforced)

**Current authority-bearing contract + absent required authority = fail closed.**

A current response must not become legacy merely because its sidecar is empty,
stripped, rejected or malformed. Legacy authorization is selected only
explicitly (empty contract), never because current authority records disappear.

## 4. Preservation (verified by tests)

| Item | Status |
|------|--------|
| Original serialized V1 answer payload | Unchanged — `ValidatedAnswer.payload()` key set unchanged; `citation_authority_contract` is not serialized |
| `CitationRef` shape | Unchanged |
| Frozen answer identities (`answer_id`) | Unchanged — authority is not an input to the digest |
| Existing refusal identities | Unchanged — `GovernedAnswerRefusal` untouched |
| Six refusal codes | Unchanged |
| F-07a Option C semantics | Unchanged |
| Historical Q5 records | Unchanged — fixtures, fixture hashes, and all 46 `answer_id` values reproduce |

## 5. Trusted construction boundary (documented)

- `validate_answer` (`app/forge/ask_cerebus/answer/service.py`) is the sole
  trusted constructor of a current answer: it sets
  `citation_authority_contract = CITATION_AUTHORITY_CONTRACT_V1` and builds the
  sidecar where the claims are validated. Consumers cannot upgrade a legacy DTO
  to current by supplying version metadata — the field is routing metadata read
  by the policy, never a security capability.
- Caller-supplied version metadata is not treated as a security capability:
  forging the current contract with missing authority fails closed; forging the
  legacy contract merely selects the weaker legacy derivation (no completeness
  claim, no upstream authority). There is no privilege escalation path.
- The in-process `CitationAuthorization` seal remains a construction barrier,
  not a cryptographic or process boundary (documented limitation; BA-45 §3).

## 6. Test corrections (old vs corrected expectations)

`test_ba46_sidecar_absent_legacy_no_completeness` used a freshly validated
answer stripped of authority as its *legacy positive control* — that encoded the
defect. It is replaced by two drivers in
`tests/test_forge_book_iv_citation_assurance_ba46.py`:

| Driver | Role | Old expectation (defective) | Corrected expectation |
|--------|------|----------------------------|-----------------------|
| `test_ba47_current_authority_removed_fails_closed` | Negative control: current contract, sidecar removed | Authorized, `authorized_for_response_legacy` | Refused `no_upstream_authority`; nothing projected; no completeness claim rendered |
| `test_ba47_genuine_legacy_keeps_v2_derivation` | Positive control: explicit legacy ingestion (contract `""`) | — | Authorized, `authorized_for_response_legacy`, no completeness claim |

Also corrected in `tests/test_forge_book_iv_citation_authority_amendment.py`:

| Driver | Correction |
|--------|------------|
| `test_ba45_missing_association_fails_closed` | Stripped current answer now asserts refused `no_upstream_authority` (was: authorized legacy) |
| `test_ba45_cross_response_authority_rejected` | Foreign records now refuse and the citation is not projected at all (was: projected with no support via legacy fallback) |

## 7. New BA-47 targeted negative controls

`tests/test_forge_book_iv_citation_assurance_ba47.py` (9 drivers, no skips/xfails):

1. Removed current authority → fail closed.
2. Foreign authority records → fail closed (empty surface does not activate legacy).
3. Rejected authority records → refused by reason (type / status / generation / contract mismatch).
4. Explicit legacy ingestion (empty contract) → legacy V2 derivation, no claim (positive control).
5. Alias-only membership → a digest of another source is refused as this citation's nested provenance.
6. Restricted exposure → internal/protected tokens never authorize.
7. Wrong-generation evidence → refused, never promoted.
8. Misleading completeness → a stripped current answer renders no completeness indicator (no citation projected, no provenance state on the surface).

## 8. Files changed (source)

- `app/forge/ask_cerebus/answer/schema.py` — `citation_authority_contract` field on `ValidatedAnswer` (not serialized).
- `app/forge/ask_cerebus/answer/service.py` — `validate_answer` sets `citation_authority_contract = CITATION_AUTHORITY_CONTRACT_V1`.
- `app/forge/book_v/presentation/citation_policy.py` — `ReferenceSurface.authority_contract`; `authorize_citation` fails closed for current contract with missing record.

Pins reconciled (old → new, recorded in `HASH_PIN_AMENDMENT.md` and
`app/forge/ask_cerebus/evaluation/versions.py`):

| File | Old digest | New digest | Kind |
|------|------------|------------|------|
| `app/forge/ask_cerebus/answer/schema.py` | `39eb630a…ff65c8` | `e0753eb1…ac9a` | canonical SHA-256 (LF-normalized) |
| `app/forge/ask_cerebus/answer/service.py` | `432719af…2035a` | `ec528562…3e0b` | canonical SHA-256 (LF-normalized) |
| `app/forge/ask_cerebus/answer/service.py` | `141b5b49…8af8a0` | `ec78eda4…f53d2` | git blob SHA-1 (UPSTREAM_PINS) |

`app/forge/ask_cerebus/answer/versions.py` self-pin (`28d7d9e…`) is unchanged: its referenced file (`answer/versions.py`) is itself unmodified.

No IV.2 or IV.3 file modified. No Evaluation V5. No routes, migrations, providers, entitlements, Books VI–VIII.
