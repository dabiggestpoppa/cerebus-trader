# PRIVACY_AND_ROUTING — BA-48

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** EV-GATE-01 (F4 — requires operator approval)
**Contract:** `OPENROUTER_PROVIDER_CONTRACT_V1`

---

## 1. OpenRouter Privacy Semantics (from documentation)

OpenRouter routes requests to downstream inference providers. Privacy handling
involves:

- OpenRouter's own handling (logging, retention, training use)
- Downstream inference provider handling (model-specific restrictions)
- Model-specific restrictions
- EU in-region routing (Business/Enterprise only): `https://eu.openrouter.ai/...`

Privacy approval (`config.privacy_approved`) is `False` by default and requires
explicit operator approval before real-provider use.

Do not assume privacy approval merely because OpenRouter supports a
privacy-related setting. Do not claim zero retention unless the selected route
actually establishes it.

---

## 2. Routing Behaviour

OpenRouter handles fallbacks automatically and picks the most cost-effective
option per request (per documentation). Model-specific routing restrictions
apply. The adapter sends requests to a single configured endpoint; routing and
fallback decisions are made by OpenRouter, not the adapter.

---

## 3. BA-48 Restrictions

- All transport fixtures are synthetic.
- No protected CEREBUS corpus may leave the local environment.
- The controlled live-evaluation configuration remains disabled until operator
  approval (`evaluation_authorized = False` by default).
- Provider call logging must not record prompt text or source material; only
  tokens, cost, latency and outcome codes.

---

## 4. Pending Operator Approvals

1. Model identifier
2. Privacy/routing conditions
3. Maximum cost
4. Maximum request count
5. Authorized synthetic evaluation dataset
6. Secret provisioning through the approved mechanism (Sites Secrets)

No credential values are recorded in this document or the project.
