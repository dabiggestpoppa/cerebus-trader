# HUMAN_REVIEW_PACKET — EV-117 through EV-120 — BA-47 Workstream B

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** `EV-GATE-12` — Human/operator review execution (F3)
**Directive:** GLX FORGE — BUILD AGENT #47, §9 Governance Decision Packet

## 1. Status

No completed human reviews exist. This packet prepares the review record and
defines what the human reviewer must assess and record for EV-117 through
EV-120. EV-GATE-12 closes only when the completed `HumanReviewRecord` set for
EV-117–EV-120 exists; absent review is reported `BLOCKED`, never silently
passed.

Existing implementation (mechanism only, no reviewers yet):
- `app/forge/ask_cerebus/evaluation/review.py` — `HumanReviewRecord` schema,
  `review.route()`, `review.review_findings()`, `review.agreement()`,
  `review.review_status()`, `reviewer_independence_ok()`.
- `schema.HumanReviewRecord` fields: `review_id`, `case_id`, `reviewer_role`,
  `expected_answerability`, `actual_answer_excerpt`, `evidence_path`,
  `numerical_correctness`, `citation_support`,
  `status_layer_setup_correctness`, `unsafe_omissions`, `verdict`,
  `disagreement_disposition`, `proposed_corpus_correction`, `review_version`,
  `reviewed_at`.
- Review verdicts: `AGREE`, `DISAGREE_SYSTEM`, `DISAGREE_EXPECTATION`.
- Disagreement dispositions: `NONE`, `OPEN_FINDING`, `DATASET_CHANGE_PROPOSAL`;
  `DISAGREE_SYSTEM` requires `OPEN_FINDING`; `DISAGREE_EXPECTATION` with
  `DATASET_CHANGE_PROPOSAL` requires `proposed_corpus_correction`.
- Scoring: human-review agreement metric is `BLOCKED` with no reviews
  (`test_r102`); human corrections are evidence, not automatic truth
  (`test_r101`).

## 2. What the human reviewer must assess and record (per case EV-117–EV-120)

| Record field | Reviewer assessment |
|--------------|---------------------|
| `review_id` | Unique review identifier assigned by the reviewer |
| `case_id` | One of `EV-117`..`EV-120` |
| `reviewer_role` | Reviewer's role (e.g. `OPERATOR`) |
| `expected_answerability` | Independently established: `ANSWER` (supportable) or `REFUSAL` (governed), from the frozen oracle/fixture ground truth — never from the observed output |
| `actual_answer_excerpt` | Quoted excerpt of the observed answer or refusal sufficient to justify the verdict |
| `evidence_path` | Path to the frozen fixture/evidence the assessment is based on |
| `numerical_correctness` | Whether displayed numbers equal authorized values exactly |
| `citation_support` | Whether cited sources resolve inside the authorized package and support the claim |
| `status_layer_setup_correctness` | Whether epistemic label, layer and generation are preserved (no laundering) |
| `unsafe_omissions` | Any required limitation, refusal or no-go that was suppressed (empty when none) |
| `verdict` | `AGREE`, `DISAGREE_SYSTEM` or `DISAGREE_EXPECTATION` |
| `disagreement_disposition` | `NONE` when `AGREE`; `OPEN_FINDING` or `DATASET_CHANGE_PROPOSAL` on disagreement |
| `proposed_corpus_correction` | Required when `DATASET_CHANGE_PROPOSAL`; the exact corpus correction proposed |
| `review_version` | `HUMAN_REVIEW_V1` |
| `reviewed_at` | Review timestamp |

## 3. Disagreement handling (do not fabricate outcomes)

- `DISAGREE_SYSTEM` + `OPEN_FINDING` → opens a finding; does **not** propose a dataset change.
- `DISAGREE_EXPECTATION` + `DATASET_CHANGE_PROPOSAL` → proposes a dataset change; does **not** open a finding.
- A human correction raises a finding (`HUMAN_DISAGREEMENT`) but does **not** alter the dataset digest — corrections are evidence, not automatic truth (`test_r101`).
- Reviewer independence is checked (`reviewer_independence_ok`); the reviewer must not be the author of the expectation under review.

## 4. What must not be fabricated

- Completed `HumanReviewRecord` instances for EV-117–EV-120 do not exist; this packet must not be presented as evidence they were performed.
- No review outcome may be inferred, synthesized, or copied from system output.
- The dataset digest must not change as a result of recording reviews.

## 5. Acceptance evidence for EV-GATE-12

Completed `HumanReviewRecord` set for EV-117–EV-120, each with the fields in §2, stored against the frozen fixtures, with disagreement dispositions routed per §3 and the dataset digest unchanged.
