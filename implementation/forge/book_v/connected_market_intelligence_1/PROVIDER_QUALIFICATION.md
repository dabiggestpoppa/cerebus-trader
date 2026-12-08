# PROVIDER_QUALIFICATION.md

**BA-53 §2 — Provider Qualification**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Mode:** Offline research only. No credentials purchased, no live provider requests, no paid services activated.

## 1. Priority instruments

| Instrument | Asset class | Required identity |
|---|---|---|
| XAUUSD | Commodity (gold spot) | XAU/USD spot — actual gold price |
| SPX | Equity index | S&P 500 cash index — actual cash index |
| ETHUSD | Cryptocurrency | ETH/USD spot — actual spot, not perpetual |

**Hard rule:** SPY, ES futures, or a CFD must never be represented as the SPX cash index. ETH perpetual prices must never be substituted for ETHUSD spot. Alternative instruments may be proposed but must retain distinct identities.

## 2. Provider research (official pages read this session)

### Twelve Data

Official docs read: `https://twelvedata.com/docs` (Getting started / API overview).

| Attribute | Finding |
|---|---|
| Coverage | Equities, forex, crypto, ETFs, funds, commodities across 250+ exchanges in 50+ countries |
| XAU/USD gold | Verified as a supported commodity instrument (XAU/USD) |
| ETHUSD | Crypto covered (ETH/USD spot expected; exact symbol spelling pending operator confirmation) |
| SPX cash index | Not confirmed from official page reads this session |
| Feed type | REST time series + WebSocket real-time price streaming |
| Real-time vs delayed | WebSocket real-time; REST historical. Delayed-feed tier not distinguished in docs read |
| Historical coverage | Time series endpoint supports historical ranges |
| Supported resolutions | M1–1m intervals documented; M5 and H1 admitted by BA-53 (§4) |
| Session semantics | Exchange-dependent; not confirmed for cash index |
| Timezone | UTC timestamps (`Z` suffix) in provider records |
| Timestamp convention | ISO-8601 `datetime` + `source_timestamp` per observation |
| Rate limits | Credit-based usage; documented under API usage/batch jobs |
| Subscription | Free tier exists; paid tiers for higher volumes |
| Private-use licensing | Available per paid tier |
| Commercial-display licensing | Venture/Enterprise plans allow commercial display subject to exchange licensing |
| Redistribution | Separate agreement required |

### Kraken

Official docs read: `https://docs.kraken.com/api-reference/market-data/get-ohlc-data` (GET /public/OHLC).

| Attribute | Finding |
|---|---|
| Endpoint | `GET https://api.kraken.com/0/public/OHLC` |
| Coverage | Crypto pairs (XXBTZUSD/XBTUSD confirmed); forex/commodities require `asset_class` (tokenized_asset / synthetic_pair) |
| XAU/USD gold | Not confirmed as a native Kraken pair |
| ETHUSD | Crypto spot pair expected (confirm exact altname) |
| SPX cash index | Not a Kraken offering |
| Feed type | REST OHLC; no streaming in this endpoint |
| Real-time vs delayed | The last entry is the current not-yet-committed (forming) bar — always provisional |
| Historical coverage | Up to 720 most recent committed entries plus the current entry (≤721 total). Older data cannot be retrieved regardless of `since` |
| Supported resolutions | interval minutes: 1, 5, 15, 30, 60, 240, 1440, 10080, 21600 → M5 (5) and H1 (60) admitted |
| Session semantics | Crypto markets continuous; no session close |
| Timezone | Unix epoch seconds in response |
| Timestamp convention | Unix timestamp per bar open; `last` cursor for polling |
| Rate limits | Public REST rate limits apply (operator to confirm) |
| Subscription | No subscription required for public OHLC |
| Private-use licensing | Public API; operator to confirm commercial terms |
| Commercial-display licensing | Operator to confirm |
| Redistribution | Operator to confirm |

**Bar-finality semantics:** The trailing (last) candle is explicitly provisional and must never be reported as final. Older data unavailable — bounded historical extraction only.

### Polygon

Official page reads returned 404 for the aggregates endpoint this session. Polygon capability for SPX cash index / XAUUSD / ETHUSD was **not confirmed**. Do not represent Polygon as qualified for any priority instrument without operator confirmation and a fresh official page read.

## 3. Instrument identity findings

| Provider | XAUUSD symbol | SPX symbol | ETHUSD symbol | Status |
|---|---|---|---|---|
| Twelve Data | XAU/USD (verified) | not confirmed | ETH/USD (expected) | Partial — SPX unconfirmed |
| Kraken | not confirmed | not offered | confirm altname | Crypto-only; SPX unavailable |
| Polygon | not confirmed | not confirmed | not confirmed | Unconfirmed this session |

No instrument substitution is made. SPX and ETHUSD remain unserved pending operator confirmation of exact symbols and licensing.

## 4. Stop conditions

- No credentials purchased or activated.
- No live provider requests made.
- SPY/ES/CFD never represented as SPX cash.
- ETH perpetual never substituted for ETHUSD spot.
