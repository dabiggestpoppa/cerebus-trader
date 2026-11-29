# TRANSPORT_SECURITY — BA-48

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Contract:** `OPENROUTER_PROVIDER_CONTRACT_V1`

---

## 1. HTTPS for Real Traffic

The adapter targets `https://openrouter.ai/api/v1/chat/completions` (default).
When no transport is injected, a real `httpx.Client` is used with TLS. The
endpoint is an explicit trusted destination, not caller-supplied.

---

## 2. No Credential Forwarding to Redirects

`httpx.Client(follow_redirects=False)` is used so that credentials in the
`Authorization` header are never forwarded to an arbitrary redirect target.

---

## 3. Bounded Response Size

`MAX_RESPONSE_BYTES = 8 * 1024 * 1024` (8 MiB). Bodies exceeding this limit
are refused as `ProviderUnknownError`.

---

## 4. Bounded Request and Response Time

- Per-call `timeout_seconds` is passed to `httpx.Client.send()`.
- Total gateway deadline is owned by `GatewayService`, not the adapter.
- `httpx.TimeoutException` normalizes to `ProviderTimeoutError`.
- `httpx.NetworkError` normalizes to `ProviderUnavailableError`.

---

## 5. Validated Content Type and Response Shape

- Non-`application/json` content types → `ProviderMalformedResponseError`.
- Missing or empty `choices` → `ProviderMalformedResponseError`.
- Missing `message.content` for structured requests → `ProviderMalformedResponseError`.
- Unparseable JSON → `ProviderMalformedResponseError`.
- Non-dict body → `ProviderMalformedResponseError`.
- Non-dict choice → `ProviderMalformedResponseError`.

---

## 6. Pre-Call Cancellation

`cancel()` is checked before the transport call. If `cancel()` returns `True`,
`ProviderCancelledError` is raised and the transport is never invoked.

## 7. Cancellation Limitation (Documented)

An in-flight synchronous `httpx` request **cannot** be interrupted mid-flight.
Cancellation is enforced *before* the transport call only; the attempt is
bounded by `timeout_seconds` instead. This is the actual cancellation behaviour
the transport provides and is documented as such rather than overclaimed.

---

## 8. No Unauthorised Outbound Requests

- The adapter only contacts the configured `api_endpoint`.
- No DNS, connection, or request is made during module import, `health()`,
  or construction.
- A disabled or misconfigured adapter never sends a request.

---

## 9. Error Messages Are Doctrine-Safe

`_safe_message()` returns generic text (`provider call exceeded timeout`,
`provider rate limited the request`, etc.). No provider payloads, credentials,
URLs with tokens, or stack traces appear in error messages, health details, or
diagnostics.
