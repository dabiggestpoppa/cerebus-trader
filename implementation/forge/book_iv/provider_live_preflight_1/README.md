# BA-49 R2 — OpenRouter Preflight Finalization (evidence)

**Book IV transport assurance, activation security and executable evaluation harness.**
Append-only evidence. Starting HEAD: `cd01bc9e6dac57e3ecfc850304ba9fb1f9157671`
(the BA-49 base commit; CI `46290162621` both jobs SUCCESS).

This package documents *implemented and executed* behavior, not intended
behavior. It never contains credentials, prompts or protected corpus material.

## What changed

All control-plane changes live in Book IV `app/forge/adapters/` (provider code
outside the frozen `app/forge/ask_cerebus/llm_gateway` package). The frozen
gateway accounting contract is *not* modified; a real clock is injected through
its existing `clock=` parameter, and spending exposure is reserved by the Book
IV `SpendingLedger` before every actual attempt.

| Requirement | Implementation |
| --- | --- |
| R2.1 Effective HTTPX timeout | Per-attempt `httpx.Client(timeout=httpx.Timeout(min(config, caller)))`; `Client.send()` carries no timeout in httpx 0.28.1 |
| R2.2 Actual bounded streaming | `send(stream=True)`, early `Content-Length` rejection, bounded decoded bytes, response/client close on every path, mid-stream cancel, no `response._content` mutation |
| R2.3 Approved model / routing | Exact approved model only; reject unapproved request model, `"unknown"`, unapproved returned model; send OpenRouter `provider` routing with `allow_fallbacks=False`; `trust_env=False` |
| R2.4 Activation | 11 shared requirements enforced whenever enabled, so an injected transport cannot bypass them |
| R2.5 Honest accounting | reject missing/invalid/negative/NaN/∞/boolean cost and bad token counts; genuine zero accepted; conservative reserve before each attempt; retain exposure on failure; halt on unknown billing |
| R2.6 Real clock | `RealClock` injected into the controlled-live composition; measured latency, remaining deadline, total duration, post-transport cancellation |
| R2.7 Structured completeness | reject truncated/missing finish reason, error envelopes, invalid content, missing metadata |
| R2.8 Executable live eval | one runner for offline (`httpx.MockTransport`) and controlled-live (real HTTPS); controlled-live genuinely executes inference when operator-approved |
| R2.9 Synthetic dataset | 16 frozen cases (8 genuine inference + 8 operational controls) with independent expected outcomes and a machine-readable receipt |
| R2.10 New acceptance | 47 new exact-named drivers in `tests/test_forge_openrouter_r2.py` |
| R2.11 Credential remediation | redacted inventory, no credential present/printed/used |

## Files

- `ACCEPTANCE.md` — exact new acceptance drivers, mapped to requirements.
- `COMMANDS.md` — exact executable commands.
- `DATASET.json` — the frozen synthetic dataset (generated from the code).
- `RECEIPT_OFFLINE.json` — real MockTransport evaluation receipt (16/16 matched).
- `LEDGER.md` — conservative spending-ledger behavior.
- `RUNBOOK.md` — operator setup and authorization steps.
- `CREDENTIAL_INVENTORY.md` — redacted credential inventory and required action.
- `VERDICT.md` — technical readiness verdict and remaining open gates.

## Not done (out of scope by directive)

- No request was placed against OpenRouter.
- No paid request, no protected corpus transmission, no production deployment.
- No previously suspected credential was printed, tested, copied or used.
- EV-GATE-01 remains OPEN pending genuine provider evaluation and signed
  approval; EV-GATE-02 remains OPEN pending owner closure; BG-C remains BLOCKED.
