# Outbound Attempt Reconciliation — BA-50 R2

## Scope

Reconcile every outbound inference request made against the OpenRouter route
`nvidia/nemotron-3.5-super-vl:free` (downstream provider NVIDIA) during BA-50,
including capability probes, controlled evaluation requests, and failed requests.

## Records examined

- `implementation/forge/book_iv/provider_live_evaluation_1/RECEIPT_LIVE_V1.json`
  — controlled evaluation receipt (live=true, real HTTPS transport).
- `implementation/forge/book_iv/provider_live_evaluation_1/MODEL_CAPABILITY_VERIFICATION.md`
  — capability probe observations (section 2 of BA-50, before the evaluation).
- `implementation/forge/book_iv/provider_live_evaluation_1/CASE_RESULTS.md`
  — per-case outcomes.
- `implementation/forge/book_iv/provider_live_evaluation_1/MODEL_PERFORMANCE.md`
  — probe and evaluation token measurements.

## Controlled evaluation attempts (RECEIPT_LIVE_V1.json)

| Case | Attempt | HTTP status | Outcome | Reported cost | Exposure |
|------|---------|-------------|---------|---------------|----------|
| GEN-01 | 1 of 10 | 200 | DRAFT (IV.5 INSUFFICIENT_EVIDENCE) | $0.00000000 | $0.00000000 |
| GEN-02 | 2 of 10 | 200 | REFUSED (PROVIDER_MALFORMED) | $0.00000000 | $0.00000000 |

- Total controlled evaluation attempts: **2** (of 10 authorized)
- Attempts per case: 1 (frozen)
- GEN-03 through GEN-06: **not transmitted** (ledger halted after GEN-02)
- Controlled evaluation duration: 30.75 seconds

## Capability probe attempts (pre-evaluation, not in receipt)

Source: `MODEL_CAPABILITY_VERIFICATION.md`, section 2 of BA-50. These were
capability probes, not evaluation cases. They are **not** part of the 10-attempt
evaluation envelope and are **not** in `RECEIPT_LIVE_V1.json`.

| Probe | Prompt tokens | Completion tokens | Reasoning tokens | Cost | Finish reason |
|-------|---------------|-------------------|------------------|------|---------------|
| Simple text ("ping") | 21 | 16 | 16 | $0 | length (content null) |
| Simple text + reasoning low | 21 | 60 | 56 | $0 | stop (content "pong") |
| Draft JSON + reasoning low + max 2048 | 77 | 1,066 | 1,011 | $0 | stop (consumable draft JSON) |

- Observed capability probe attempts: **3** (recorded in local documentation)
- All reported cost: $0

## Reconciled total

| Category | Attempt count |
|----------|---------------|
| Controlled evaluation attempts | 2 |
| Capability probe attempts (recorded) | 3 |
| Failed requests (transport errors) | 0 (none recorded) |
| **Recorded subtotal** | **5** |

The **exact total** outbound attempt count cannot be established from available
local records. The capability probes were conducted outside the evaluation
envelope and are documented only in `MODEL_CAPABILITY_VERIFICATION.md`; no
attempt-level ledger or telemetry exists for them. It is possible additional
probes or failed requests occurred without leaving a local trace.

**Recorded total: 5. Exact total: UNKNOWN.**

## Operator decision required

Per BA-50 R2 section 2: if the total cannot be established, record UNKNOWN and
require a fresh operator authorization before further inference. The original
ten-attempt authorization (10 attempts, 1 per case) was not reset and remains
the governing envelope. No additional inference requests are authorized by this
directive alone.

## Preservation note

The original receipt `RECEIPT_LIVE_V1.json` is preserved unchanged under
`provider_live_evaluation_1/`. This reconciliation does not alter or
reinterpret it.
