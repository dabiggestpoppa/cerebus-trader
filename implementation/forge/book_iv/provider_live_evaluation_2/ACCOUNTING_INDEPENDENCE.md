# Accounting Independence Correction — BA-50 R2

## Defect

The adapter's `_parse_response()` previously validated completion content,
structured JSON, and finish reasons **before** calling `_parse_usage()`.
This meant a malformed completion (null content, invalid JSON, truncated
finish reason) could prevent valid billing metadata from being recognized.

The original GEN-02 failure demonstrated this defect: the provider response was
malformed (no consumable content), billing was never established, and the
spending ledger recorded `settle_failure` and halted on "unknown billing" —
even though the provider may have reported valid zero-cost usage that was
simply never read.

## Required behavior (BA-50 R2 section 3)

Billing validity and answer validity are established independently, in this
order:

1. **A. Transport and response-envelope validity** — HTTP status, content type,
   JSON parseability, choices array, error envelopes.
2. **B. Provider/model identity and route validity** — returned model identity
   explicitly approved, returned downstream provider identity matches the
   approved route (case-insensitive).
3. **C. Billing metadata validity** — usage object, token counts, cost (validated
   by `_parse_usage()`). A genuine reported zero is accepted; missing or
   invalid accounting is unknown billing and halts the ledger.
4. **D. Completion content validity** — finish reason, content presence. A
   truncated finish reason or null content refuses the completion but does **not**
   invalidate established billing.
5. **E. Structured draft validity** — JSON content parses against the schema.
   Invalid or missing JSON refuses the draft but does **not** invalidate
   established billing.
6. **F. Answer admissibility** — IV.5 validation against the authorized package.

## Correction applied

`app/forge/adapters/openrouter.py`, `_parse_response()`:

- Moved `usage = self._parse_usage(body.get("usage"))` and
  `self._billing_established = True` to **before** completion-content and
  structured-draft validation.
- A truncated finish reason (`length`, `content_filter`) no longer raises
  `ProviderMalformedResponseError`. It sets `content_refused = True`, producing
  an empty `LLMResponse.text` and `structured=None` while billing remains
  settled.
- Invalid JSON content similarly produces `structured=None` without raising.
- The gateway maps `structured=None` to a governed refusal; billing stays
  settled and the attempt is recorded.
- Unknown billing (missing/invalid/negative/NaN/infinite cost) still raises
  `UnknownBillingExposure` and halts the ledger as before.
- Any nonzero charge on the free-only route halts the ledger via reserve
  overrun in `settle_success`; it is never rounded to zero.

## Test coverage

New tests in `tests/test_forge_openrouter_adapter.py` and
`tests/test_forge_openrouter_r2.py` cover all required combinations:

| Scenario | Behavior |
|----------|----------|
| Valid content + valid billing | Success, billing settled, structured draft accepted |
| Null content + valid billing | Billing settled, completion refused (`text=""`, `structured=None`) |
| Truncated content + valid billing | Billing settled, completion refused (`finish_reason` preserved) |
| Invalid JSON content + valid billing | Billing settled, draft refused (`structured=None`) |
| Valid content + missing billing | Unknown billing, `UnknownBillingExposure`, ledger halts |
| Missing content + missing billing | Unknown billing, `UnknownBillingExposure`, ledger halts |
| Unapproved provider/model | `ProviderUnknownError`, ledger halts on unknown billing |
| Unexpected nonzero cost (free route) | Ledger halts on reserve overrun, cost never rounded to zero |

## Safeguards preserved

- Mandatory spending ledger constructed before any real attempt.
- Known zero reported cost distinguished from missing cost.
- Immediate halt on any nonzero reported charge (reserve overrun).
- Immediate halt on unknown billing.
- No paid fallback: `allow_fallbacks: false`.
- No relaxation for paid models: zero reserve requires both pricing directions
  at zero with a bound pricing record.
- Frozen `LLMProvider` interface and IV.4 accounting contract not modified.
