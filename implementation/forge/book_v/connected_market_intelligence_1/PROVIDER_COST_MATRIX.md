# PROVIDER_COST_MATRIX.md

**BA-53 §3 — Provider Cost and Access Matrix**
**Mode:** Offline / private-alpha. No purchases, no activations.

## 1. Matrix by instrument

| Instrument | Free tier | Credentials required | Paid subscription | Display / redistribution license | Existing adapter reusable | Missing mappings |
|---|---|---|---|---|---|---|
| XAUUSD | Twelve Data free tier (limited credits) | API key | Yes, for volume/commercial display | Commercial display subject to exchange licensing (Venture/Enterprise); redistribution needs separate agreement | `TwelveDataAdapter` exists; XAU/USD symbol mapping must be confirmed | XAUUSD → provider symbol spelling |
| SPX | Not confirmed | API key | Yes | Commercial display license required; cash index redistibution rights separate | `PolygonAdapter` exists but SPX unconfirmed; `TwelveDataAdapter` SPX unconfirmed | SPX cash index symbol (not SPY/ES/CFD) |
| ETHUSD | Not confirmed | API key | Yes | Crypto display terms per provider | `KrakenAdapter` / `TwelveDataAdapter` exist; symbol mapping unconfirmed | ETHUSD spot symbol (not perpetual) |

## 2. What can be obtained free

- Twelve Data free tier: limited credits for time series and quotes (real-time WebSocket may require paid tier).
- Kraken public REST OHLC: no subscription, but 720-candle cap and provisional trailing candle.

Nothing is free for commercial display without a license review. All free data is for the private-alpha offline demonstration only.

## 3. What requires credentials

All three providers require an API key for authenticated requests. Credential environment variables are operator-provided (see OPERATOR_DATA_CONFIGURATION.md). No credentials are committed or logged.

## 4. What requires a paid subscription

- Twelve Data: paid tier for higher rate limits, commercial display, and real-time WebSocket.
- Polygon: paid subscription for market data entitlements (not confirmed this session).
- Kraken: public OHLC is free; commercial/enterprise terms require operator confirmation.

## 5. What requires an additional display or redistribution license

- Twelve Data: Venture/Enterprise allow commercial display subject to exchange licensing; redistribution requires a separate agreement.
- Polygon: operator to confirm commercial-display and redistribution terms.
- Kraken: operator to confirm commercial terms.

## 6. Existing adapters reusable without modification

| Adapter | Provider | Instruments confirmed | Timeframes | Status |
|---|---|---|---|---|
| `TwelveDataAdapter` | Twelve Data | EURUSD, XAUUSD, USDJPY, AUDJPY, EURJPY, BTCUSD | M5, H1 | Reusable; XAUUSD mapping to confirm |
| `KrakenAdapter` | Kraken | BTCUSD | M5, H1 (interval 5/60) | Reusable; 720-cap, provisional trailing candle |
| `PolygonAdapter` | Polygon | (unconfirmed) | (unconfirmed) | Present but unqualified |

## 7. Narrowly scoped mappings missing

- XAUUSD → exact provider symbol spelling (Twelve Data XAU/USD verified; Kraken/Polygon unconfirmed)
- SPX cash index → exact provider symbol (not confirmed by any provider this session; must not use SPY/ES/CFD)
- ETHUSD spot → exact provider symbol (not perpetual; unconfirmed)

## 8. Recommended lowest-cost viable private-alpha arrangement

Use the existing `TwelveDataAdapter` over the Twelve Data free tier for XAUUSD spot (symbol verified) plus crypto coverage for ETHUSD, both at M5/H1, offline-only, with fixture-labeled demonstration data until the operator provisions credentials. No new vendors introduced.

## 9. Operator provisioning requirements

Exact requirements per provider are recorded in OPERATOR_DATA_CONFIGURATION.md (bounded execution envelope). No provider is activated and no data is purchased without explicit operator authorization.
