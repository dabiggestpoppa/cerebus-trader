# Browser acceptance (§15)

Executed, not simulated. Playwright headless Chromium against a running
`PRIVATE_STAGING` application on `127.0.0.1:18456`, with an operator provisioned
by the CLI.

```
CEREBUS_BASE_URL=http://127.0.0.1:18456 \
PYTHONPATH=. python scripts/ba55_browser_acceptance.py \
    --token-file <token file> --screenshots-dir .../private_deployment_qualification_1/screenshots
```

Result: **27 of 27 checks pass, one unexpected HTTP failure: none.**
Receipt: `screenshots/BROWSER_ACCEPTANCE.json`.

## Checks

| Check | What it proves |
|---|---|
| wrong credential is refused | a bad token leaves the user on the login screen |
| refusal message leaks no credential or reason detail | the message names no account and echoes no input |
| operator login reaches the application shell | a provisioned credential opens the terminal |
| canonical ask returns 200 | the Ask surface answers |
| ask response is a governed question outcome | the response is a CEREBUS envelope, not free text |
| rendered answer area is not empty | text reached the screen, not only the network |
| insufficient-evidence question is refused, not answered | `INSUFFICIENT_EVIDENCE` refusal renders |
| models inventory returns 200 | the registry route answers |
| models inventory is non-empty and registry-resolved, count=8 | the eight registered models render |
| gold model is rendered on screen | `XAU.GAME…` appears in the DOM |
| gold model is identified as materializable | the page states the one runnable model |
| research inventory returns 200 | the research route answers |
| research inventory carries evidence, count=10 | ten source cards render |
| research is rendered on screen | the cards are in the DOM |
| statistics endpoint returns 200, gate=EV-GATE-09 | the statistics route answers |
| statistics are labelled unratified with their source identity, count=2 | each carries `UNRATIFIED`, its gate, digest, sample size |
| no statistic is presented as an unconditional trading probability | each carries a conditioning event; the word "unconditional" is absent |
| markets surface returns 200 | the market route answers |
| live-market unavailability is stated, not fabricated, count=6 | six instruments say unavailable instead of showing a price |
| readiness reports each dependency | every dependency has a status |
| readiness includes persistence, corpus and inference | the six dependency names are present |
| readiness reports the private-staging persistence as durable | `persistence.durable is true` |
| readiness screen renders content | the System screen shows the report |
| logout returns to the login screen | sign out works |
| mobile login reaches the application shell | 390×844 viewport login works |
| mobile navigation opens the models screen | the hamburger drawer works on mobile |
| credential is not persisted in browser storage | no token in `localStorage`, `sessionStorage`, cookies or the URL |

## Screenshots

Eight PNG files, captured with the token input cleared first, so no credential can
appear in an image:

```
01_ask_screen.png   02_ask_answer.png   03_governed_refusal.png   04_models.png
05_research.png     06_markets.png      07_readiness.png          08_mobile_models.png
```

## Not covered

* No page was checked at every breakpoint; one desktop viewport and one mobile
  viewport were used.
* No screenshot or check covers an expired session in the browser; expiry is
  proven by test with an injected clock and by `401` after revocation.
* The production profile has no browser run, because it stays blocked.
