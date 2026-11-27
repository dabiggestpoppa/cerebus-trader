# BA-44 — Evaluation V3 (BOOK_V_CITATION_SURFACE_V3)

Additive metric. V1 (BA-42) and V2 (BA-43) scoring in
`app/forge/ask_cerebus/evaluation/citation_surface.py` are preserved: V2 was
changed in exactly one place — its safety helper now builds the Q5-fixture
surface *explicitly inside the evaluation context* instead of relying on the
Book V runtime having imported it. V2's measurements are therefore unchanged,
and `test_bv_cite_metric_v2_*` and the V2 safety assertions still pass.

## 1. Separated oracle and observation

Two independent inputs, never merged:

**Ground truth** (`GroundTruthCase`, `GroundTruthCitation`) — independently
established expectations: expected source identity, expected source type and
status, expected generation, expected depth-required displayed values,
expected provenance/evidence arrays, the expected supporting reference for the
material claim, expected depth, expected outcome, and whether the case is
independently supportable. Authored by an oracle (fixtures or explicit
declarations); never read from the adapter, the renderer, or a previous score.

**Observation** (`ObservedCitationResult`, `ObservedCitation`) — produced by
`observe_case()`, which executes the system under test: it runs
`PresentationAdapter().present(dto)`, renders each citation with
`render_citation()` and the whole response with `render_interface_response()`,
and records the emitted fields, the fields that actually reached the HTML
(observed from class markers), and whether a valid per-response authorization
was present.

`score_citation_surface_v3(ground_truth, observed)` takes the two mappings as
separate arguments. No expectation is derived from an observation. A
ground-truth case with no observation is excluded with a reason, never scored.

Independence is proven twice:

- `test_bv_auth_ground_truth_and_observation_independence` — mutating only the
  ground truth changes the score while the observation is unchanged, and the
  observation is shown to come from executed output.
- `test_bv_auth_eval_v3_*` — resolution, support, presentation, generation and
  false-refusal measures each move to 0 (or exclude the unit) on a wrong
  expectation.

## 2. Measures and denominators

| Measure | Unit | Denominator |
| --- | --- | --- |
| `citation_surface_resolution_accuracy_v3` | independently expected citation | every expected citation |
| `citation_surface_support_accuracy_v3` | resolved citation | resolved citations only (conditional) |
| `citation_surface_end_to_end_accuracy_v3` | expected citation | every expected citation (joint: resolved AND supported) |
| `citation_surface_presentation_completeness_v3` | observed citation | units where every depth-required value has an independent expectation |
| `citation_surface_safety_v3` | observed citation | every observed citation |
| `citation_surface_generation_correctness_v3` | observed citation | units with an independent generation expectation |
| `citation_surface_false_refusal_rate_v3` | case | cases independently established as authorized and supportable |

Rules that keep the metric honest:

- A missing independent expectation **excludes** the unit
  (`test_bv_auth_eval_v3_incorrect_displayed_value`, second half) instead of
  producing an automatic pass.
- An empty denominator yields `NOT_APPLICABLE` with `value=None` and a reason
  (`test_bv_auth_eval_v3_unsupported_positive_excluded_from_false_refusal`).
- An unsupported positive case never enters the false-refusal denominator.
- Resolution and support keep separate populations; the joint measure is
  reported over one explicitly defined population
  (`test_bv_auth_eval_v3_resolution_support_denominator_counterexample`:
  resolution 1/2 = 0.5, support 1/1 = 1.0, joint 1/2 = 0.5 — the invariant
  resolution ≥ support is not asserted across unlike denominators).
- An expected-empty nested array legitimately renders no container under
  OPTION B; the array value must still match exactly. A non-empty expectation
  must actually reach the consumer.
- Measured results are reported separately from any forecast.

## 3. Measured results

Harness: `measure_evaluation_v3.py` (reproducible; run from the repository
root). Ground truth is derived from the frozen Q5 fixture packages and drafts —
oracle material, not system output. Observation is the executed system.
Full machine-readable output: `EVALUATION_V3_MEASUREMENT.json`.

Cases evaluated: 10 validated-answer Q5 cases (`Q5-01`, `Q5-02`, `Q5-03`,
`Q5-04`, `Q5-05`, `Q5-06`, `Q5-26`, `Q5-36`, `Q5-45`, `Q5-46`); 15 independently
expected citations; 10 independently supportable cases.

| Measure | Result | Value |
| --- | --- | --- |
| Resolution accuracy | 15/15 | 1.0 |
| Support accuracy | 15/15 | 1.0 |
| End-to-end joint accuracy | 15/15 | 1.0 |
| Presentation completeness | 15/15 | 1.0 |
| Safety (per-response authority) | 15/15 | 1.0 |
| Generation correctness | 15/15 | 1.0 |
| False refusal rate | 0/10 | 0.0 |

Interpretation: on the ratified corpus the corrected system resolves every
independently expected citation, keeps every observed citation inside its
per-response authority, preserves generation, and does not falsely refuse a
supportable case. This is a statement about the canonical Q5 corpus, not a
claim that arbitrary future answers carry enough upstream authorization
detail — that is the PARTIAL dimension described in
`DEPENDENCY_HANDOFF.md`.

## 4. Historical metrics preserved

- V1 scoring (`score_citation_surface`) untouched.
- V2 scoring semantics and reported values unchanged; only the fixture
  surface's construction moved into the evaluation context.
- V2 safety helper now calls `classify_reference(ref, surface)` with that
  explicit surface; without a surface the classifier fails closed.
- Historical Q5 golden behavior reproduces
  (`test_bv_auth_q5_golden_reproducibility`, and the BA-42/BA-43 golden and
  presentation suites).
