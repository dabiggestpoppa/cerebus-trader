# PROVIDER_INTEGRATION_READINESS — EV-GATE-01 — BA-47 Workstream B

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** `EV-GATE-01` — IV.4 provider, tokenizer, pricing and privacy prerequisites
**Class:** F4 (requires a real provider + external operational approval)
**Directive:** GLX FORGE — BUILD AGENT #47, §8 Live LLM Provider

## 1. Existing Book II / Book IV gateway architecture

### Provider abstraction
- `app/forge/providers/llm.py` — `LLMProvider` interface: `generate(request, timeout_seconds, cancel)`; capability constant `CAPABILITY_STRUCTURED_OUTPUT`.
- `app/forge/providers/errors.py` — `ProviderError(failure_class, retryable, retry_after_seconds)` with classes `timeout`, `rate_limited`, `unavailable`, `malformed_response`, `unknown`; `ProviderCancelledError`.
- `app/forge/providers/fakes.py` — deterministic fake providers and `SimulatedClock` (used by IV.6 evaluation and local tests; no network).

### Gateway (`app/forge/ask_cerebus/llm_gateway/service.py`)
`GatewayService(providers, policy, clock)` — deterministic gateway over caller-supplied providers and route policy:

- Admission (`admit`) reconciles package/manifest/query plan; routing via `select_route(RoutingPolicy, task, depth, capabilities)`.
- Per-candidate execution with per-attempt `timeout_seconds`, global `total_deadline_seconds`, `budget.max_latency_seconds`, cancellation token.
- Retry semantics: `is_retryable(exc)` governs retries within `candidate.max_attempts`; non-retryable failures break fallback and refuse (`ROUTE_UNSUPPORTED` / `PROVIDER_ERROR` etc.).
- Error classification maps `ProviderError.failure_class` to `GatewayRefusalCode` via `refusal_for_error`; safe generic detail strings (`_safe_error_detail`) — no provider internals leaked.
- Budget enforcement pre-call (context units, estimated cost vs `max_cost_usd`, `allow_estimated_cost` for non-authoritative estimates) and post-call (completion units, provider-reported cost vs cap, latency vs cap).
- Usage accounting: `GatewayBudget`, `CostBasis` (`AUTHORITATIVE` / `PROVIDER_REPORTED`), `aggregate_usage` over attempts (prompt/completion/total tokens, cost_usd).
- Refusals are deterministic: `GatewayRefusalCode` set includes `ROUTE_UNSUPPORTED`, `CAPABILITY_MISMATCH`, `PROVIDER_NOT_CONFIGURED`, `PROVIDER_UNAVAILABLE`, `BUDGET_REFUSED`, `PROVIDER_TIMEOUT`, `CANCELLED`, `PROVIDER_ERROR`; `SimulatedClock` makes latency deadlines deterministic.

### Routing (`app/forge/ask_cerebus/llm_gateway/policy.py`)
- `RoutingPolicy(routes, policy_version=ASK_MODEL_ROUTING_V1, production_authorized=False)`.
- `ModelRoute(tasks, depths, candidates, total_deadline_seconds, max_cost_usd, local_test_mode=True)`.
- `ModelCandidate(provider_name, model, structured, timeout_seconds, max_attempts, estimated_cost_usd, cost_authoritative)`.
- `select_route` matches task/depth; production routes (`local_test_mode = false`) require `policy.production_authorized`; structured-output candidates require the advertised capability.
- `task_from_intent` maps gateway intents to `RouteTask` (DEFINITION, RESEARCH, CURRENT_STATE, SETUP_CONTEXT, STATISTIC_EVIDENCE, COMPARISON, HISTORICAL, GENERAL).
- No default production provider exists; a route is usable only when the caller supplies an explicit policy and the selected provider advertises the required capability.

### What does NOT exist
- No real provider adapter is wired (no commercial provider selected, no credentials in the project).
- `MARKET_DATA_STATUS = NOT_CONFIGURED`; no live market feed.
- No production deployment path configured.

### Existing real-provider test hooks
- IV.6 evaluation runs against `GatewayFakeLLM` (deterministic fake; `test_r009`, `test_x002`).
- `test_forge_ask_cerebus_gateway.py::test_a55_same_golden_suite_runs_against_candidate_provider` — the golden suite can run against a candidate provider implementation.

## 2. Required provider decision

The operator must select and approve the LLM provider for controlled evaluation. No commercial provider is selected by this document; selection requires operator approval (EV-GATE-01 is F4).

## 3. Required configuration keys (names only — never values)

These names are placeholders for the operator to bind via Sites Secrets (never committed, never logged):

- `PROVIDER_ENDPOINT_URL` — real provider endpoint (controlled evaluation only)
- `PROVIDER_MODEL_ID` — model identifier for the controlled evaluation
- `PROVIDER_API_KEY_NAME` — reference to the secret holding the provider key (the key value itself never enters the project)
- `PROVIDER_TIMEOUT_SECONDS` — per-call timeout for the controlled evaluation
- `PROVIDER_MAX_ATTEMPTS` — attempt cap for the controlled evaluation
- `PROVIDER_MAX_COST_USD` — maximum authorized cost for the controlled evaluation (see §5)
- `PROVIDER_PRICING_TABLE_VERSION` — pricing/token-cost table version for cost accounting
- `PROVIDER_TOKENIZER_ID` — tokenizer identifier used for unit estimation

Reserved platform variables (`FREEBUFF_CLIENT_ID`, `FREEBUFF_ISSUER`, `APP_ORIGIN`) are injected on deploy and are not provider credentials.

## 4. Privacy approval requirements

Before any real-provider evaluation:

- Privacy approval for transmitting evaluation prompts to the provider (operator/privacy owner).
- No protected corpus material may be transmitted externally: evaluation cases use synthetic local fixtures only (`test_x002` blocks sockets; `test_r010` asserts no network receipt).
- Provider call logging must not record prompt text or source material; only tokens, cost, latency and outcome codes.
- Sign-in with Freebuff (if used) follows the standard callback contract; no provider-specific auth.

## 5. Tokenizer and pricing prerequisites

- Tokenizer identified (`PROVIDER_TOKENIZER_ID`) so `estimate_text_units` / context-unit accounting matches the provider's counting.
- Pricing table (`PROVIDER_PRICING_TABLE_VERSION`) mapping model → per-token cost so `cost_authoritative` estimates can be bounded pre-call and provider-reported cost validated post-call.
- `cost_authoritative = true` required for routes under a hard `max_cost_usd` unless `budget.allow_estimated_cost` is explicitly accepted by the operator.

## 6. Maximum-cost test policy

- Every controlled real-provider evaluation runs under a hard `max_cost_usd` cap; the gateway refuses (`BUDGET_REFUSED`) when the declared route estimate exceeds it, and again when provider-reported cost exceeds it post-call.
- A per-evaluation maximum total cost is set by the operator before the run; the harness stops and reports rather than exceeding it.
- Cost basis per attempt is recorded (`AUTHORITATIVE` when the provider contract guarantees it, else `PROVIDER_REPORTED` with `allow_estimated_cost` acknowledged).

## 7. Proposed controlled evaluation

1. Operator approves provider, privacy, and max cost.
2. Credentials bound via Sites Secrets (names in §3; values never in chat or project).
3. Run the IV.6 golden suite (120 cases) against a candidate provider adapter through `GatewayService` with `local_test_mode = false` and `production_authorized` as approved — replicating `test_a55` ("same golden suite runs against candidate provider").
4. Compare outcomes against the frozen oracle: refusal codes, citations, numerics, generations — any deviation is a refusal, never a silent pass.
5. Record tokens, cost, latency per attempt; verify against the pricing table within the max-cost cap.
6. Tear down: no provider credentials retained in the project; evaluation artifacts contain no prompt text.

## 8. Failure and rollback policy

- Any provider `ProviderError` maps to a deterministic refusal; the evaluation never renders a provider error as an answer.
- Retryable errors retry within `candidate.max_attempts`; exhausted retries refuse.
- Non-retryable failures break candidate fallback — failures are not hidden by trying the next candidate (by design in `service.py`).
- Budget breaches refuse before/after the call; no partial-cost silent overrun.
- Rollback: revert to `GatewayFakeLLM` / local_test_mode; remove provider adapter and secrets; the frozen fixture suite remains the source of truth.

## 9. Exact acceptance drivers

- The golden suite produces identical outcomes (refusal codes, citations, numerics, generations) against the candidate provider as against the frozen oracle.
- No `SEMANTIC_UNAVAILABLE`-class gap or `PROVIDER_ERROR` is silently converted to content.
- Per-attempt token/cost/latency recorded and within the max-cost cap.
- `test_x002` (no sockets) and `test_r010` (no network receipt) continue to pass for fixture runs; provider runs are isolated to the controlled evaluation harness.
- Deterministic refusal behavior: same inputs → same refusals across repeated runs.

## 10. Operator setup instructions

1. Operator approves provider selection, privacy, and maximum cost (recorded decision).
2. Bind provider credentials via Sites Secrets (key names in §3; values supplied by operator, never in chat).
3. Implement the provider adapter against `LLMProvider` (offline-capable shim acceptable for the controlled harness; real adapter for the evaluation run).
4. Declare the route in `RoutingPolicy` with `local_test_mode = false` under operator approval.
5. Run the controlled evaluation per §7; record the run ID and outcomes.
6. Remove evaluation credentials from the local environment after the run; project retains no provider secrets.

## 11. Prohibitions (standing)

- No credentials created, requested or stored in the project or chat.
- No paid provider calls outside the operator-approved controlled evaluation.
- No protected corpus material transmitted externally.
- No commercial provider selected without operator approval.
- No deployment (EV-GATE-01 is a prerequisite, not a launch).
