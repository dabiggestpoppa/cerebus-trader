# HASH_PIN_AMENDMENT — BA-45

**Book IV.5 citation authority amendment 1 — governed hash-pin reconciliation.**
**Append-only record. No earlier evidence document is overwritten.**

## 1. Authorization

BA-45 §0 authorizes a narrowly scoped amendment to Book IV.5 for citation and
supporting-evidence authorization, and §9 authorizes a narrow, documented
reconciliation of the hash guards that the authorized amendment invalidates.
Nothing else in IV.5 is authorized to change.

## 2. Amended identities (authoritative pins)

The canonical identity is SHA-256 over the file content with CRLF normalised to
LF, matching `regression.blob_id`'s text-filter semantics. Every line below is
parsed and verified by
`test_ba45_frozen_fixture_and_hash_pin_integrity`.

```text
app/forge/ask_cerebus/answer/citation_authority.py 564e051c730453329faa11c6680e0f8446b9d395d52d920e9311b3e4a1f82927
app/forge/ask_cerebus/answer/schema.py e0753eb15d392f62a1291299e29961aae1e48bff939b7c506f0bb8535f12ac9a
app/forge/ask_cerebus/answer/service.py ec5285627fec7e37ba19a7d7d9eb05124e32537603f59fe7ee34ea741f463e0b
app/forge/ask_cerebus/answer/__init__.py e91d6812694d3b61fbb773dfe41a392984ca9035d35d708e411a7aba5e7fb878
```

## 3. Original identities and permitted diffs

| File | Pre-amendment SHA-256 | Permitted diff | Requirement |
| --- | --- | --- | --- |
| `app/forge/ask_cerebus/answer/citation_authority.py` | *(absent)* | New module. `CitationAuthority`, `build_citation_authority`, `authority_for`, `source_identity_digest`, contract version, completeness states. | §3, §5 |
| `app/forge/ask_cerebus/answer/schema.py` | `18bdb6133f0f23f4c7be4d8906a0f3b50e5bdb9ea08031bf7445e9af3c7753e7` | `e0753eb15d392f62a1291299e29961aae1e48bff939b7c506f0bb8535f12ac9a` | BA-47: one defaulted field `citation_authority_contract` on `ValidatedAnswer` (authority-contract discriminator). Not serialized; `payload()` key set unchanged. | §3, §4 |
| `app/forge/ask_cerebus/answer/service.py` | `12d438945ec19c6feb32caac794ccfdd54f52c19fef53c6b2e1e23912c979d92` | `ec5285627fec7e37ba19a7d7d9eb05124e32537603f59fe7ee34ea741f463e0b` | BA-47: `_validated_answer` sets `citation_authority_contract=CITATION_AUTHORITY_CONTRACT_V1`; no change to `answer_id`, record, outcome or refusal path. | §5 |
| `app/forge/ask_cerebus/answer/__init__.py` | `99ed90fc953d08957f5b3b360cf16901646bc8a7ec7549cf79caa2800a82dc4a` | Export the amended contract. | §5 |

No other file in `app/forge/ask_cerebus/answer/` differs from the BA-44 baseline
`fbf220a1f23e62814b11de95677746266d8db4ec`; that is asserted against the pinned
baseline commit, not against a clean working tree.

### 3a. Frozen tree identities at `fbf220a`

A git tree id covers its whole subtree transitively, so one recorded id per
frozen directory proves the entire directory is byte-identical. These are
recorded because a shallow CI clone does not contain the baseline commit
(and a guard that only works on a full clone is not a guard). Each value below
was read at `fbf220a` and re-checked at `HEAD`.

```text
implementation/forge/book_i 32146efade6be377924dba774365e64e37563845
implementation/forge/book_ii 70414b60e75f32e633288d36c538392c92d3a8b6
implementation/forge/book_iii 6dff0a1e2762990ce6784b411128d91821c724a4
implementation/forge/book_iv/bloc_iv_5 aeb0f56a16e15466326061ac69b61c5f5f8da5ad
implementation/forge/book_iv/bloc_iv_6 2d3f22d88e0e5535b48e87af7dfc5895855be35b
implementation/forge/book_iv/security_amendment_1 1ef91df58ad16796ed4b0041fb5fcf829c372457
implementation/forge/book_iv/historical_lineage_amendment_1 ba8dbb147e0318f1eb8728c01dd49c14bb801fea
app/forge/ask_cerebus/context 2995f4dc9dd4497925ad55b2e37dcddfa0efa5aa
app/forge/ask_cerebus/llm_gateway ada4de10a566b6909cec3ad6e3802c34cd6d3ff8
app/forge/service/routes.py e83fa101f97b7f99a1ee9894d27f4672f0efbfda
```

The difference-based check still runs wherever the baseline commit is present,
because a diff names the offending path while a tree id only proves equality.

## 4. Upstream pin reconciliation (IV.6 guard)

`app/forge/ask_cerebus/evaluation/versions.py::UPSTREAM_PINS` pins the git blob
identity of `answer/service.py`. The authorized diff invalidates the recorded
identity, so the pin is reconciled — not removed, not widened, not made to accept
arbitrary hashes.

| Guard (test) | Protected file | Hash kind | Original | Amended | Action |
| --- | --- | --- | --- | --- | --- |
| `test_x006_frozen_upstream_hashes_are_unchanged` | `app/forge/ask_cerebus/answer/service.py` | git blob SHA-1 (`UPSTREAM_PINS`) | `dd6e3792b169c2b1db59cc107e580582bef31155` | `141b5b4967c59a3619ee6427975dd727138af8a0` | Update one value |

`test_x006` still asserts exactly ten pins and zero changed pins;
`test_am1_r27`'s canonical-content guard and `test_c88` do not protect this file
and are unchanged. No guard was deleted or weakened; the discriminator is
unchanged (an unauthorized byte anywhere in any pinned file still fails).

## 5. Mutation verification

Performed in a throwaway checkout (`C:/tmp/wt-ba45-mutation`), never in the
working tree:

| Check | Method | Result |
| --- | --- | --- |
| Amended source matches the recorded pin | `test_ba45_frozen_fixture_and_hash_pin_integrity` on the committed tree | PASS |
| One-byte uncommitted mutation of `schema.py` | appended a comment; digest assertion | FAILS as required |
| **Committed** mutation of `service.py` | `git commit` inside the temporary checkout, then the same assertions | FAILS as required |
| Restoring the original bytes | `git checkout --` inside the temporary checkout | PASS again |
| Unrelated IV.5 files unchanged | full clone: `git diff --name-only fbf220a -- app/forge/ask_cerebus/answer` | only the four authorized paths |
| Unrelated frozen trees unchanged | recorded tree ids (§3a), verified in every clone including shallow CI | identical |
| Unrelated frozen trees unchanged | full clone: `git diff --name-only fbf220a -- book_i..book_iv, context, llm_gateway, routes.py` | empty |

A clean working tree alone is not accepted as evidence: the committed-mutation
case is the one that matters, and it fails.

## 6. Scope

- Only the four authorized IV.5 files are re-pinned.
- Exactly one `UPSTREAM_PINS` value changes.
- No historical ratification document is edited.
- Migrations, routes, Book I–III, IV.1–IV.4, IV.6 evaluation source, providers and
  entitlements are untouched.
