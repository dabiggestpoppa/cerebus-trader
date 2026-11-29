# TOKEN_COST_ACCOUNTING — BA-48

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Contract:** `OPENROUTER_PROVIDER_CONTRACT_V1`

---

## 1. Honest Usage Normalization

Usage is taken from the provider-reported `usage` object in the response:

| Field | Source | Missing behavior |
|---|---|---|
| `prompt_tokens` | `usage.prompt_tokens` | `0` |
| `completion_tokens` | `usage.completion_tokens` | `0` |
| `total_tokens` | `usage.total_tokens` or `prompt + completion` | `0` |
| `cost_usd` | `usage.cost` | `0.0` |

Missing usage or cost data collapses to zero rather than being fabricated. It is
**never** presented as billing truth.

---

## 2. Measured vs Estimated

- Provider-reported usage is **measured**.
- Zero-filled values (when the provider omits usage) are **not** measured; they
  are absent data collapsing to zero.
- Cost basis (`AUTHORITATIVE` vs `PROVIDER_REPORTED` vs `UNKNOWN`) is owned by
  `GatewayService` via `CostBasis`, not the adapter.

---

## 3. Returned Model Identity

The provider-resolved `model` field from the response body is preserved in
`LLMResponse.model`, not the request model (OpenRouter may resolve an alias to a
concrete model). If `model` is absent or empty, the request model is used.

---

## 4. Cost Control Distinctions

The adapter does not implement spend controls. The following distinctions are
documented for the gateway/operator:

1. **Pre-call estimated exposure** — owned by `GatewayService` via
   `ModelCandidate.estimated_cost_usd` and `GatewayBudget.max_cost_usd`.
2. **Configured maximum completion** — `OpenRouterConfig.max_completion_tokens`
   mapped to `max_tokens`.
3. **Actual reported cost** — provider-reported `usage.cost`.
4. **Aggregate retry/fallback exposure** — owned by `GatewayService` over
   attempts.
5. **Provider-account spending controls** — outside the adapter's scope.

A post-call budget refusal does not undo money already spent. The adapter
describes only what it measured; it does not guarantee external spending limits.

---

## 5. Controlled Evaluation Harness

The controlled evaluation harness must have:
- A bounded attempt count (owned by `ModelCandidate.max_attempts`).
- A conservative total exposure estimate (owned by `GatewayBudget`).

No actual paid requests are made in BA-48; all tests use synthetic mocked HTTP
responses.
