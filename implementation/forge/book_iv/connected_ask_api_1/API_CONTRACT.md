# BA-51 — Ask CEREBUS HTTP Contract (`FORGE_ASK_CEREBUS_HTTP_V1`)

The payloads below are the actual payloads produced by the local application
(`python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` with the
deterministic offline provider). Field names and shapes are the contract.

## 1. Authentication

Every request to `POST /forge/v1/ask` must carry:

```
Authorization: Bearer <session token>
```

- The token is hashed and resolved through `ForgeAuthenticationService`
  (session → revocation → expiry → user state). There is no anonymous path.
- A missing, malformed, unknown, revoked or expired credential returns the
  same `401` body; nothing distinguishes the cases.
- The local composition prints one development token at startup. It is
  regenerated per process and is never returned by any HTTP response.

## 2. Authorization

Authenticated identity roles resolve to capability atoms on an
`AuthorizationContext` (Book VI seam). `POST /forge/v1/ask` requires:

```
corpus.read.member
```

An authenticated caller without that atom receives `403`; retrieval is never
entered.

## 3. Request

```
POST /forge/v1/ask
Content-Type: application/json
Authorization: Bearer <token>
X-Request-Id: fg-optional-correlation-id

{
  "query": "What is the gold game setup on XAUUSD?",
  "detail": null
}
```

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `query` | string | yes | 1–2000 characters; whitespace-only is refused 422 |
| `detail` | string | no | ≤64 chars; reserved for future detail selection |

## 4. Response envelope (all statuses)

```json
{
  "contract": "FORGE_ASK_CEREBUS_HTTP_V1",
  "request_id": "fg-033c9ac99447d4f8",
  "outcome": "...",
  "...": "outcome-specific fields"
}
```

Headers: `X-Request-Id`, `Cache-Control: no-store`.

## 5. Supported answer (`200`)

```json
{
  "contract": "FORGE_ASK_CEREBUS_HTTP_V1",
  "request_id": "fg-033c9ac99447d4f8",
  "outcome": "ANSWER",
  "inference_mode": "deterministic-offline",
  "stage": "presentation",
  "code": null,
  "plan_id": "PLAN.8335efa9e1a2a094a1a840517daa88ed",
  "package_id": "PKG...",
  "route_id": "ask-cerebus-offline",
  "data": {
    "contract_version": "BOOK_V_PRESENTATION_CONTRACT_V1",
    "schema_version": "BOOK_V_PRESENTATION_SCHEMA_V1",
    "outcome": "VALIDATED_ANSWER",
    "answer_id": "ANS.871ab93b952bf1b563f788c51c957885",
    "depth": "OPERATOR",
    "sections": [
      {
        "section_id": "MODEL_LAYER",
        "heading": "MODEL / LAYER",
        "bullets": ["MOD.XAU.GAME.V1: layer L3 status CANDIDATE"],
        "claim_ids": ["AC-01"]
      }
    ],
    "claims": [
      {
        "claim_id": "AC-01",
        "text": "The authorized package reports 68 percent promotion for this question.",
        "section_id": "MODEL_LAYER",
        "epistemic_label": "VALIDATED",
        "layer": "L3",
        "generation": "XAU.GAME",
        "source_refs": ["EV.XAU.SUPPORTED.V1"],
        "citation_ids": ["CI-01"]
      }
    ],
    "citations": [
      {
        "source_ref_id": "CL.XAU.GAME.SUPPORTED.V1",
        "source_ref_type": "CLAIM",
        "source_status": "VALIDATED",
        "provenance_refs": [],
        "evidence_refs": ["EV.XAU.SUPPORTED.V1"],
        "generation": "XAU.GAME",
        "supporting_evidence_refs": [],
        "provenance_status": "COMPLETE"
      }
    ],
    "numbers": [
      {
        "value_text": "68 percent promotion",
        "unit": "",
        "source_ref_id": "EV.XAU.SUPPORTED.V1",
        "normalized": "68 percent promotion"
      }
    ],
    "limitations": [],
    "as_of": "",
    "code": "",
    "detail": "",
    "findings": [],
    "record": {},
    "outcome_service": "ANSWER",
    "plan_id": "PLAN.8335efa9e1a2a094a1a840517daa88ed",
    "package_id": "PKG...",
    "route_id": "ask-cerebus-offline",
    "inference_mode": "deterministic-offline",
    "question": "What is the gold game setup on XAUUSD?"
  }
}
```

## 6. Governed refusal (`200`)

A refusal is a **successful governed outcome**, not an HTTP error: the
consumer must render it.

```json
{
  "contract": "FORGE_ASK_CEREBUS_HTTP_V1",
  "request_id": "fg-0d6a2f6c1f0f7f31",
  "outcome": "REFUSAL",
  "inference_mode": "deterministic-offline",
  "stage": "presentation",
  "code": "INSUFFICIENT_EVIDENCE",
  "plan_id": "PLAN.251bb247cfd7cd4296d8de20ae554d88",
  "package_id": "PKG...",
  "route_id": "ask-cerebus-offline",
  "data": {
    "contract_version": "BOOK_V_PRESENTATION_CONTRACT_V1",
    "schema_version": "BOOK_V_PRESENTATION_SCHEMA_V1",
    "outcome": "GOVERNED_REFUSAL",
    "answer_id": "ANS...",
    "depth": "OPERATOR",
    "sections": [],
    "claims": [],
    "citations": [],
    "numbers": [],
    "limitations": [],
    "as_of": "",
    "code": "INSUFFICIENT_EVIDENCE",
    "detail": "...",
    "findings": ["NUMERIC_EVIDENCE_MISSING"],
    "record": {}
  }
}
```

## 7. Gateway / provider refusal (`502`)

Returned when the governed gateway refuses before an answer exists (no
configured provider for a live state question, provider timeout, unapproved
route, admission failure). The body never contains answer sections.

```json
{
  "contract": "FORGE_ASK_CEREBUS_HTTP_V1",
  "request_id": "fg-1b0c...",
  "outcome": "PROVIDER_REFUSAL",
  "inference_mode": "deterministic-offline",
  "stage": "gateway",
  "code": "UPSTREAM_REFUSED",
  "plan_id": "PLAN...",
  "package_id": "PKG...",
  "route_id": "",
  "data": {
    "outcome": "GATEWAY_REFUSAL",
    "code": "UPSTREAM_REFUSED",
    "detail": "...",
    "plan_id": "PLAN...",
    "package_id": "PKG...",
    "route_id": ""
  }
}
```

## 8. Context refusal (`200`)

When context assembly refuses before any provider call (contract mismatch,
exposure violation, unauthorized detail):

```json
{
  "outcome": "RETRIEVAL_REFUSAL",
  "stage": "context",
  "code": "CONTEXT_CONTRACT_UNSUPPORTED",
  "data": { "outcome": "CONTEXT_REFUSAL", "code": "CONTEXT_CONTRACT_UNSUPPORTED", "detail": "", "plan_id": "PLAN..." }
}
```

## 9. Error states

| Status | `outcome` | When |
|--------|-----------|------|
| `401` | `AUTHENTICATION_REQUIRED` | absent / invalid / expired credential |
| `403` | `CAPABILITY_REQUIRED` | authenticated, missing `corpus.read.member` |
| `422` | `MALFORMED_REQUEST` | blank query, missing field, body schema violation |
| `500` | `INTERNAL_ERROR` | unexpected internal failure (safe envelope only) |
| `502` | `PROVIDER_REFUSAL` | governed gateway refusal |

## 10. Readiness

```
GET /forge/v1/ask/readiness
```

```json
{
  "contract": "FORGE_ASK_CEREBUS_HTTP_V1",
  "request_id": "fg-...",
  "status": "ready",
  "inference_mode": "deterministic-offline",
  "dependencies": {
    "corpus_index": { "status": "ready", "generation": 1 },
    "retrieval": { "status": "ready", "service": "AskCerebusRetrievalService" },
    "context": { "status": "ready", "service": "DetailAwarePackager" },
    "gateway": { "status": "ready", "provider_mode": "deterministic-offline" },
    "validator": { "status": "ready", "contract": "IV.5" },
    "presentation": { "status": "ready", "service": "PresentationAdapter" },
    "authentication": { "status": "ready" }
  },
  "dev_credential": "FORGE_ASK_DEV_TOKEN"
}
```

`status` is `degraded` when no corpus generation is published. Missing
measurements are `null`/`unavailable`; an observed zero is `0`.
