# BA-52 — Interactive CEREBUS Frontend Handoff

The backend is connectable as of BA-51. This document is what a frontend build
needs; it does not contain frontend implementation.

## 1. Startup

```bash
# from the repository root (Windows / Git Bash / POSIX)
py -3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The process prints exactly one local development credential:

```
FORGE ask development credential (local only): Bearer <token>
```

That token is regenerated per process, is not returned by any HTTP response and
must not be committed. Send it as `Authorization: Bearer <token>`.

```bash
curl -s http://127.0.0.1:8000/forge/v1/ask/readiness | py -3 -m json.tool

curl -s -X POST http://127.0.0.1:8000/forge/v1/ask \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"What is the gold game setup on XAUUSD?"}'
```

## 2. Consumer states the UI must render

| HTTP | `outcome` | UI state |
|------|-----------|----------|
| 200 | `ANSWER` (`data.outcome == VALIDATED_ANSWER`) | Answer: depth badge, sections, claims with epistemic labels, citations, numbers |
| 200 | `REFUSAL` (`GOVERNED_REFUSAL`) | Refusal: code, findings, "no answer was issued" |
| 200 | `RETRIEVAL_REFUSAL` | Refusal at context stage |
| 401 | `AUTHENTICATION_REQUIRED` | Sign-in required |
| 403 | `CAPABILITY_REQUIRED` | Not entitled; show required capability |
| 422 | `MALFORMED_REQUEST` | Input error |
| 502 | `PROVIDER_REFUSAL` | Unavailable: retryable, no partial answer |
| 500 | `INTERNAL_ERROR` | Generic failure with `request_id` |

Two rules the UI must not break: a refusal is never rendered as an answer, and
a citation/number is never displayed outside the returned `data` (no client-side
enrichment or reformatting of numbers).

## 3. Payload shapes

Complete request/response examples, including the validated answer, governed
refusal and provider refusal, are in `API_CONTRACT.md` (§3–§10) in this
directory. The presentation object is the ratified Book V DTO:
`contract_version = BOOK_V_PRESENTATION_CONTRACT_V1`,
`schema_version = BOOK_V_PRESENTATION_SCHEMA_V1`.

## 4. Existing UI component inventory (reusable as-is)

`app/forge/book_v/ui/components.py` — pure deterministic HTML renderers over
`BookVInterfaceResponse`; no network, no state:

- `render_depth_badge(depth)`
- `render_citation`, `render_citations`
- `render_numbers`
- `render_claim`, `render_section`, `render_answer_sections`
- `render_limitations`, `render_eligibility`
- `render_refusal`, `render_validated_answer`, `render_governed_refusal`
- `render_interface_response` (dispatch on outcome)

`app/forge/book_v/ui/versions.py` pins the component contract version. These
renderers take the DTO the endpoint returns, so a frontend can reuse them
directly (server-rendered) or port their structure to a component library.

## 5. Remaining frontend integration dependencies

1. **Session acquisition.** The local token is a development credential only.
   A real sign-in flow (and token refresh) must be built; the backend contract
   is already bearer-token based and uniform on failure.
2. **Role provisioning.** `corpus.read.member` must be granted to end-user
   accounts; today only the exported composition grants it.
3. **Durable persistence.** Sessions and canonical state are in-memory in the
   local composition; a restart invalidates tokens.
4. **Streaming (optional).** No streaming endpoint exists; responses are single
   JSON documents.
5. **Readiness polling.** `GET /forge/v1/ask/readiness` is the only health
   surface; there is no websocket/SSE channel.
6. **Error copy.** Codes are stable; human-facing text is the frontend's.
