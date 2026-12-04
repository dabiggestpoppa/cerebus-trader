# BA-50 gate decision

| Gate | Disposition | Basis |
|---|---|---|
| First real inference | EXECUTED | 2 real HTTPS outbound attempts against OpenRouter; responses received and processed through the governed path |
| Transport compatibility | PASS | Endpoint reachable, HTTP 200, provider routing to Nvidia honored, allowlisted endpoint, no redirects/proxy |
| Model compatibility | PARTIAL | Structured output reachable and consumable for GEN-01; GEN-02's response was malformed (unknown billing) — output not consumable for every case within the authorized limit |
| Independent validation | PASS | IV.5 ran and issued a governed refusal for GEN-01; validation functioned |
| Controlled evaluation | FAIL | `all_matched: false`; coverage incomplete; 0/6 matched; ledger halted |

## EV-GATE-01

**OPEN.** It remains open unless its complete binding acceptance requirements and genuine operator ratification are satisfied. One provider request succeeding (or two, here) does not close it; the live evaluation did not pass acceptance.

## EV-GATE-02

Preserved: existing owner-closure status unchanged.

## BG-C

**BLOCKED** (unchanged).

## Operator ratification

Not obtained; the evaluation result is reported as measured. The next action,
if the operator chooses one, is a decision on EV-GATE-01 — not another
execution attempt.
