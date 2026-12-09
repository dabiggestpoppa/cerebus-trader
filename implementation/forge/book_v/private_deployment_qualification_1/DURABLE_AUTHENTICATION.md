# Durable authentication and revocation (§4)

## Provisioning

`scripts/ba55_provision_operator.py` is the only way to create an operator.

```
provision   --email <addr> --role RESEARCH_ADMIN --ttl-minutes <n> --token-out <file>
revoke      --session-id <id>
revoke-token --token-out <file>
revoke-all  --user-id <id>
status
```

Rules the command enforces:

* no default account exists — a fresh private database has zero operators, and
  `status` shows `operators: 0`;
* the credential is a random 256-bit value; only its SHA-256 digest is stored;
* the raw token is written once to `--token-out` with owner-only permissions, or
  printed once to stdout with a warning; it is never logged and never placed in a
  URL;
* the session lifetime is bounded by `--ttl-minutes` and reported as
  `expires_at`;
* the command refuses to run when the schema is not `OK`; it never migrates.

Observed output of the browser-lane provisioning:

```
{
  "expires_at": "2026-12-09T02:08:53.672457+00:00",
  "role": "RESEARCH_ADMIN",
  "session_id": "bbe9888eb278456588dc1acba2f8aff7",
  "token_digest": "94fda5918c1b1920a4e876ec2558e34262179f56409402c4b9cd7a9574082ad2",
  "user_id": "d3ccc48673364ed0affa828abe02ec20"
}
```

## Verification and refusal

Login is verified through `GET /forge/v1/ask/session/verify`, not the
unauthenticated readiness probe. An arbitrary non-empty string is refused with
`401`. The login screen shows the outcome on the form itself:

> Credential rejected by the server: it is missing, invalid, expired or revoked.

That message names no account, no reason and no credential. The browser check
`wrong credential is refused` and `refusal message leaks no credential or reason
detail` both pass.

## Bounded lifetime

`ForgeAuthenticationService.open_session(ttl=...)` stores `expires_at`.
Authentication after that instant fails. The test uses an injected clock so the
expiry is proven, not assumed.

## Durable revocation

`POST /forge/v1/session/revoke` revokes the calling session. The rehearsal proves
the durability of that act:

| Step | Observed |
|---|---|
| start private staging, authenticate | `/forge/v1/ask`, `/markets`, `/models`, `/research` all `200` |
| restart the process | the same session still authenticates (`200`); snapshot identity and digest unchanged |
| revoke the session | all five protected paths `401` |
| restart again | all five protected paths still `401` |

Before the write boundary was added, the third restart returned `200` on every
surface: the revocation had been lost with the process. That defect is recorded
and fixed, and the fixed run is the one in `REHEARSAL_RECEIPT.json`.

## Logout in the browser

Sign out clears page memory only. The credential is never written to
`localStorage`, `sessionStorage`, a cookie or the URL; the browser check
`credential is not persisted in browser storage` passes after login and after
logout. The server-side revocation endpoint is the durable half of the same act.
