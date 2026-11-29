# LIVE_EVALUATION_ENTRY_GATE — BA-48

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** EV-GATE-01 (F4 — requires operator approval)
**Status:** OPEN — pending operator approval and real-provider evaluation

---

## 1. Provider Decision (Proposal, Not Authorized)

| Item | Value |
|---|---|
| Candidate | OpenRouter |
| Selected model | Awaiting owner approval |
| Structured-output capability | Verify against selected model |
| Privacy route | Awaiting approval |
| Tokenizer revision | Awaiting confirmation |
| Pricing table revision | Awaiting confirmation |

No paid model, no paid inference request, no production activation.

---

## 2. Cost Decision (Proposal, Not Authorized Spending)

| Limit | Proposed Value |
|---|---|
| Maximum aggregate evaluation budget | $5 |
| Initial smoke evaluation requests | ≤ 10 |
| Maximum attempts | Explicitly bounded (per candidate) |
| Automatic model fallback outside approved routes | Not allowed |

These are proposals only; no spending is authorized by BA-48.

---

## 3. Required Operator Approvals

1. Model identifier
2. Privacy/routing conditions
3. Maximum cost
4. Maximum request count
5. Authorized synthetic evaluation dataset
6. Secret provisioning through the approved mechanism (Sites Secrets)

No credential values are recorded in chat, project, or documentation.

---

## 4. Controlled Live-Evaluation Instructions

1. Operator approves provider selection, privacy, and maximum cost (recorded
   decision).
2. Bind provider credentials via Sites Secrets (key names per
   PROVIDER_INTEGRATION_READINESS.md §3; values supplied by operator, never
   in chat).
3. Declare the route in `RoutingPolicy` with `local_test_mode = false` under
   operator approval.
4. Run the IV.6 golden suite against the candidate provider through
   `GatewayService`, replicating `test_a55` ("same golden suite runs against
   candidate provider").
5. Compare outcomes against the frozen oracle: refusal codes, citations,
   numerics, generations — any deviation is a refusal, never a silent pass.
6. Record tokens, cost, latency per attempt; verify against the pricing table
   within the max-cost cap.
7. Tear down: no provider credentials retained in the project; evaluation
   artifacts contain no prompt text.

---

## 5. Gate Status

**EV-GATE-01:** OPEN pending real-provider evaluation and signed approval.
**Do not close EV-GATE-01 based on mocked transport tests.**
