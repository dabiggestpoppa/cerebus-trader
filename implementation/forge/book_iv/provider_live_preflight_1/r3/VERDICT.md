# BA-49 R3 Verdict

## READY_FOR_FIRST_CONTROLLED_INFERENCE

The executable pathway is a real execution engine, not a readiness script. The
offline run traverses the governed path (GatewayService → OpenRouterAdapter →
MockTransport → draft guard → IV.5 → Book V) and the controlled-live path uses
the identical runner with a real client.

Measured evidence:

- Offline: 16/16 cases matched; coverage 16 expected / 16 observed / 0 missing;
  8 genuine + 8 adversarial; presentation verified; provider cost `$0.0008`.
- Twelve R3 acceptance controls pass (`tests/test_forge_openrouter_r3.py`).
- Preflight fails closed with no configuration and passes with the full
  operator configuration, printing the derived reserve `$0.010752`.
- Controlled-live refuses without operator approval and refuses an adversarial
  case list as offline-only.
- No paid inference was performed. No credential was read, printed or used. No
  protected corpus material was transmitted.

## Gates that remain open (not R3 technical blockers)

- **EV-GATE-01** — open: genuine provider evaluation and signed approval still
  require the operator's authorized first run.
- **EV-GATE-02** — open: owner closure.
- **BG-C** — blocked.

R3 stops at technical readiness for the separately authorized first controlled
inference. It does not authorize or perform that inference.
