# BA-58 — Interactive application and functional intelligence

Operator record. Written after operator acceptance failed on static cards.
No new architecture, no planning book. Existing governance, authentication,
persistence and the qualified Podman stack are unchanged.

Branch `forge`, base commit `3d1da48`. Application delivery: `d4b574a`
(`feat(ba-58): make the operator application interactive and its answers
substantive`). This record and its screenshots are the next commit on the same
branch.

## 1. Ask CEREBUS

| Item | State |
|---|---|
| One submit handler on `#question-form` (`preventDefault`) | Done — click and Enter both submit, exactly one POST |
| No page reload, no authentication loss | Verified in the browser suite |
| Loading state (`Governing…`, input disabled) | Done |
| Answer / refusal / error rendering | Done |
| Follow-up questions, session history, no stale response after logout | Done (abort on logout) |

Two real defects were found and fixed beyond the form:

* `app/forge/frontend/server.py` injected an inline `<script>`; the application's
  own CSP (`script-src 'self'`) refused it on every load. The config is now read
  by the served script instead.
* The frontend element map used camelCase keys while the markup uses hyphenated
  ids, so the login screen could not be opened. Corrected.

## 2. Substantive local answers

`app/forge/ask_cerebus/offline_inference.py` composed one generic sentence
("The authorized package supplies the context for this answer."). It now builds
the draft from the authorized package itself: one claim per substantive item
(MODEL identity, status, version, layer, scope; CLAIM status, join, identity
key, verbatim result; EVIDENCE metric, conditioning event, population, sample
size, OOS) plus inherited limitations. Every number is copied verbatim from a
package fact, and a screen mirrors the frozen IV.5 rules so a draft can never
introduce a claim the validator would have to veto.

Observed on the running stack (`deterministic-offline`):

```
outcome ANSWER
"The authorized model MOD.XAU.GAME.L1_L2_L3.V1 is recorded with status OBSERVED.
 Its version is V1. Its layer is CROSS_LAYER. Its market scope is XAUUSD."
claims 1 · citations 1
```

Justified refusal (unsupported question):

```
outcome REFUSAL · code INSUFFICIENT_EVIDENCE · data.outcome GOVERNED_REFUSAL
```

Refusals still come from the IV.5 validator, not from the drafter.

## 3. Real inference readiness (not activated)

`app/forge/ask_cerebus/composition.py` carries the provider seam:
`FORGE_ASK_PROVIDER=offline|openrouter`. Default is `offline`; an unknown value
fails closed; the OpenRouter adapter is imported lazily, only after opt-in, and
construction makes no network call. Readiness now reports:

```json
{"selected": "offline", "model": "deterministic-offline-v1",
 "available": true, "live": false, "missing_requirements": []}
```

Operator requirements to enable live inference (all in the environment, never
in frontend code): `FORGE_ASK_PROVIDER=openrouter`,
`FORGE_OPENROUTER_ENABLED=true`, `FORGE_OPENROUTER_API_KEY`,
`FORGE_OPENROUTER_PRIVACY_APPROVED=true`,
`FORGE_OPENROUTER_EVALUATION_AUTHORIZED=true`,
`FORGE_OPENROUTER_MODEL` (default `nvidia/nemotron-3.5-super-vl:free`),
`FORGE_OPENROUTER_STRUCTURED_OUTPUT=true`,
`FORGE_OPENROUTER_PRICING_REVISION`, `FORGE_OPENROUTER_TOKENIZER_REVISION`,
`FORGE_OPENROUTER_ROUTING_POLICY` (single provider, `allow_fallbacks:false`),
`FORGE_OPENROUTER_MAX_COMPLETION_TOKENS`,
`FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD`,
`FORGE_OPENROUTER_INPUT_USD_PER_1K`, `FORGE_OPENROUTER_OUTPUT_USD_PER_1K`,
`FORGE_OPENROUTER_MAX_BUDGET_USD`, `FORGE_OPENROUTER_MAX_OUTBOUND_ATTEMPTS`.
Privacy approval is the operator's decision: enabling live sends the minimized
authorized package to OpenRouter. `scripts/forge_openrouter_preflight.py
--mode preflight` validates the set without inference.

## 4. Screens

* **Models** — searchable registry, instrument and layer filters, selection into
  a workspace with definition, lifecycle, state snapshot, substates, structural
  levels, setup eligibility, limitations and an as-of cutoff resolver. Missing
  outputs state their dependency.
* **Intelligence** — instrument views for XAUUSD / SPX / ETHUSD with layer
  states, bias, setup eligibility, provenance and data quality; unavailable
  outputs name the missing dependency.
* **Chart** — OHLC candlestick workspace with instrument and timeframe
  selectors, pan, zoom, crosshair, inspection, replay and shared
  instrument/snapshot/cutoff identity with the model panel. **No candles are
  drawn** because no canonical bars exist (see §6).
* **Research** — search, instrument/model filters, evidence expansion with
  findings, sample size, population, conditioning event, target, OOS status,
  missing-field explanations, and "ask about this evidence" into Ask CEREBUS.
* **System** — observed readiness, inference mode and provider availability.

Design: black-and-gold kept; default button styling replaced; one sidebar with
active navigation; responsive panels and mobile layout; real empty, loading and
error states.

## 5. Corpus integration

Three authorized setup cards that existed but were never loaded are now indexed
through the same Book I builder and compiled with zero gaps:

* `SET.XAU.QUARTER_ZONE.V1` — gold quarter-zone execution doctrine
* `SET.FIB.REKEY.V1` — rekey ladder (132/168 entries, −25 conditional extension)
* `SET.JPY.CARRY_ROLE_GATE.V1` — basket role gate

Serve-corpus counts: evidence 10, claims 10, models 7 (now canonical `MOD.`
ids), setups 3, index objects 30, `missing_sources` empty.

## 6. Named dependencies that remain

| Missing | Consequence |
|---|---|
| No canonical OHLC series (`feed_registered_no_verified_window`) | Chart shows no candle; OHLC, pan/zoom, crosshair, replay code is present but unexercised with data |
| SPX and ETHUSD absent from the governed feed registry | Only XAUUSD is configured; the others report `NOT_CONFIGURED` |
| `COORDINATE_PROJECTION_NOT_APPLIED` on `SNAP.LOCAL-PODMAN.V1` | No structural levels, fib extensions, retracements or quarter handles exist to draw; setup eligibility is `null` |
| Seeded snapshot digest is the placeholder `sha256:aaaa…` | Digest shows as a value but carries no content identity |
| Statistics `UNRATIFIED` (EV-GATE-09) | Evidence cards keep their unratified classification; no approval is implied by display |
| No canonical SPX quarter-handle card, monthly first-three-day structure, full Asian/London structure or temporal distributions source | Not wired; nothing was invented |
| Model route expects registry ids; answer claims publish `MOD.` ids | `GET /models/MOD.…` returns `UNKNOWN_MODEL` while `GET /models/XAU.…` returns 200 — naming inconsistency to reconcile |
| `research_period` is not an authorized numeric fact key | Study-period digits stay out of claim text (IV.5 numeric law); needs an amendment, not a drafter hack |

## 7. Verification

```
pytest tests -q                 -> 3217 passed, 40 skipped
scripts/ba55_browser_acceptance.py (rebuilt stack, 127.0.0.1:8443)
                                -> 39/39 PASS, exit 0, 0 console errors
```

Browser interactions exercised: sign in, click Ask, Enter Ask, follow-up,
model selection, model expansion, instrument selection, timeframe change, chart
pan/zoom, candle inspection, historical snapshot selection, model state
inspection, research search, evidence detail, ask about evidence, justified
refusal, no unexpected navigation. Evidence: `ba58_screenshots/` (12 PNG plus
`BROWSER_ACCEPTANCE.json`).

## 8. Operator update and rebuild (existing local installation)

The WSL deployment clone is now detached at the delivered commit and its tree
is clean. Git refuses to read the Windows working copy across the `/mnt/c`
boundary (`dubious ownership`, and `-c safe.directory` does not reach the
transport process), so the update travels as a bundle created from the local
repository:

```bash
# On Windows, in the repository
git bundle create %TEMP%\ba58.bundle forge

# In WSL
wsl.exe -d Ubuntu-24.04 -u cerebus
export XDG_RUNTIME_DIR=/run/user/1000
cd ~/cerebus-trader
git fetch /mnt/c/Users/wifik/AppData/Local/Temp/ba58.bundle 'refs/heads/forge:refs/heads/forge-ba58'
git checkout -f forge-ba58
podman-compose --env-file .env.private-staging -f docker-compose.private-staging.yml build app
podman rm -f cerebus-private-staging_app_1
podman-compose --env-file .env.private-staging -f docker-compose.private-staging.yml up -d app
```

After a push of `forge` to the remote, the clone can instead use
`git fetch origin forge && git checkout -f FETCH_HEAD`.

Schema and data are untouched; no migration runs for this change. The port
mapping stays `127.0.0.1:8443->8000/tcp`. `podman-compose` echoes the database
password in its console output — do not paste that output.

## 9. Source commit

```
branch forge
base     3d1da48
delivery d4b574a   application: Ask, inference, corpus, frontend, acceptance
record   this commit  documentation and screenshots
```

Not pushed to the remote; the operator installs from the local bundle (see §8).
