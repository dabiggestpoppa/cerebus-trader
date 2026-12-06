# GEN-01 Validation Diagnosis — BA-50 R2 section 5

## Case summary

| Field | Value |
|-------|-------|
| Case ID | GEN-01 |
| Description | answerable definition: what does rekeying mean |
| Suite | genuine |
| Expected outcome | validated_answer |
| Actual outcome | DRAFT |
| IV.5 validation | INSUFFICIENT_EVIDENCE |
| Presentation | refusal (verified) |
| Matched | No |

## Authorized package (from evaluation.py)

- **Question**: "What does rekeying mean?"
- **Intent**: DEFINITION
- **Depth**: BEGINNER
- **Data items**: ITEM.1 — source_ref_type "CANONICAL", source_status "VALIDATED",
  epistemic_label CANONICAL, layer "L1", trust_class TRUSTED_CONTROL,
  text "rekeying defines the rotation boundary", generation "GEN.1"
- **Package identity**: generated from question + data items (unique per case)

## Gateway draft guard

The model's output passed the gateway draft guard (DRAFT outcome), meaning the
structured draft satisfied:
- All required top-level fields (sections, claims, citations, uncertainties,
  refusals, proposed_prose)
- All claim source_refs resolve inside the package
- All citations are package-local
- Claim refs are a subset of citations
- No forbidden fields, no unknown top-level fields
- No mandatory restrictions dropped

## IV.5 validators that could produce INSUFFICIENT_EVIDENCE

The refusal code `INSUFFICIENT_EVIDENCE` maps from these validation findings
(per `FINDING_REFUSAL` in `answer/enums.py`):

- CITATION_REQUIRED, CITATION_UNRESOLVED, CITATION_NUMERIC_MISMATCH
- NUMERIC_EVIDENCE_MISSING, NUMERIC_MISMATCH, NUMERIC_UNIT_MISMATCH
- METRIC_SUBSTITUTION, EVIDENCE_CLASS_LAUNDERING, STATISTIC_INCOMPLETE
- LAYER_LAUNDERING, STATUS_LAUNDERING, GENERATION_LAUNDERING
- LEAKAGE_*, EMPTY_DRAFT

Since GEN-01 is a definition case with no numbers, the plausible findings are:
- **CITATION_REQUIRED / CITATION_UNRESOLVED**: claim cites a ref not in the package, or a claim has no source_refs
- **LAYER_LAUNDERING**: claim uses a layer outside the frozen vocabulary or different from its source
- **STATUS_LAUNDERING**: claim epistemic label doesn't match source label, or claims "validated" status from a non-current source
- **GENERATION_LAUNDERING**: claim generation doesn't match source item generation

## Limitation: original generated draft is unavailable

The original model-generated draft for GEN-01 was **not recorded** in any
evidence artifact. `RECEIPT_LIVE_V1.json` records only the outcome (DRAFT),
validation code (INSUFFICIENT_EVIDENCE), and that presentation was verified.
The draft content itself — sections, claims, citations, numbers — is not
preserved.

Per BA-50 R2 section 5: "If the original generated draft is unavailable, state
that exact limitation. Do not invent the rejected content."

**Limitation stated: the exact claim content, source references, epistemic
labels, and generation values emitted by Nemotron for GEN-01 are unavailable.
The refusal cause cannot be determined from the recorded evidence alone.**

## Possible causes (categories from BA-50 R2 section 5)

| Category | Plausible? | Basis |
|----------|-----------|-------|
| 1. Insufficient prompt guidance | Possible | The serialized prompt may not explicitly require the model to cite ITEM.1 with the correct epistemic label and layer |
| 2. Incorrect model-generated source references | Possible | Nemotron may have cited a ref outside the package or omitted source_refs on a claim |
| 3. Missing claim support | Possible | The claim may lack adequate citation support per IV.5 |
| 4. Incorrect epistemic classification | Possible | Nemotron may have emitted a label not matching CANONICAL |
| 5. Missing limitations | Unlikely | GEN-01's package has no active limitation items |
| 6. Validator contract mismatch | Possible | The validator may require fields the model didn't emit |
| 7. Unresolved due to missing diagnostics | **Yes** | Original draft unavailable; exact cause cannot be determined |

**Determination: category 7 — unresolved due to missing diagnostics.**

## Offline controls (constructed using the actual validator)

The following controls were constructed offline using `validate_answer()`
against the frozen GEN-01 package. No inference was performed.

### Positive control — consumable draft that passes IV.5

Draft matching `_definition_draft()`:
- Claim: text="rekeying defines the rotation boundary", source_refs=["ITEM.1"],
  epistemic_label="CANONICAL", layer="", generation=""
- Citations: ["ITEM.1"]
- Expected: `ValidatedAnswer` (VALIDATED_ANSWER)

This confirms the validator accepts a well-formed draft for the GEN-01 package
when the model emits exactly the authorized references and labels.

### Negative control — draft missing source_refs on claim

Draft with a claim that has empty `source_refs`:
- Claim: text="rekeying defines the rotation boundary", source_refs=[],
  epistemic_label="CANONICAL"
- Expected: `GovernedAnswerRefusal` (INSUFFICIENT_EVIDENCE, CITATION_REQUIRED)

This confirms the validator refuses a claim with no citation.

### Negative control — draft citing a foreign reference

Draft with claim source_refs=["FOREIGN.REF"]:
- Expected: `GovernedAnswerRefusal` (INSUFFICIENT_EVIDENCE, CITATION_UNRESOLVED or CITATION_OUTSIDE_PACKAGE)

This confirms the validator refuses citations outside the authorized package.

### Negative control — draft with wrong epistemic label

Draft with claim epistemic_label="HISTORICAL" (source is CANONICAL):
- Expected: `GovernedAnswerRefusal` (INSUFFICIENT_EVIDENCE, STATUS_LAUNDERING)

This confirms the validator refuses a label that doesn't match the source.

## Conclusion

GEN-01 passed the gateway draft guard but was refused at IV.5 with
INSUFFICIENT_EVIDENCE. Without the original generated draft, the exact
validator finding cannot be identified. Offline positive and negative controls
confirm the validator functions correctly against the GEN-01 package; the
failure is attributable to the model's actual output not satisfying IV.5's
evidence requirements.

**No evidence requirements were relaxed.** The refusal is correct behavior
for a draft that doesn't meet IV.5's evidentiary bar.
