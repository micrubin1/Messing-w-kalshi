# Experiment 1.2 — Market Discovery & Data Extraction

## Objective

Build a data layer on top of the authenticated Kalshi client (Experiment 1.1)
that can discover markets, retrieve real-time pricing/volume data, access
orderbooks, and organize everything into analysis-ready DataFrames.

## Architecture

```
┌───────────────────────────────────────────────────────────────┐
│                     MarketDataClient                          │
│                                                               │
│  Discovery           Detail              Analysis             │
│  ─────────           ──────              ────────             │
│  get_series()        get_market_details() markets_to_df()     │
│  get_events()        get_market_snapshot() series_to_df()     │
│  get_markets()       get_orderbook()      market_summary_stats│
│  get_all_markets()   get_orderbook_df()   search_markets()    │
│  search_markets()    format_orderbook()                       │
│  batch_get_markets() get_trades()                             │
│                                                               │
│  ┌─────────────────────────────────────────────────────────┐  │
│  │              KalshiAuthClient (Exp 1.1)                 │  │
│  │  RSA-PSS signing · session management · auto-refresh    │  │
│  └─────────────────────────────────────────────────────────┘  │
└───────────────────────────────────────────────────────────────┘
```

## Kalshi Data Hierarchy

```
Series  (e.g. "US GDP")
  └─ Events  (e.g. "Q1 2026 GDP Growth")
       └─ Markets  (e.g. "GDP above 2.5%?" — binary yes/no contract)
```

## API Endpoints Used

| Endpoint | Auth | Purpose |
|----------|------|---------|
| `GET /series` | No | List all series with category/tag filters |
| `GET /series/{ticker}` | No | Detail for one series |
| `GET /events` | No | List events with status/series filters |
| `GET /events/{ticker}` | No | Event detail with nested markets |
| `GET /markets` | No | List/filter/batch markets |
| `GET /markets/{ticker}` | No | Full market detail |
| `GET /markets/{ticker}/orderbook` | No | Live bid depth |
| `GET /markets/trades` | No | Recent public trades |

## Key Findings

### Orderbook Structure
- Kalshi returns **bids only** (no separate asks array)
- In binary markets: a YES bid at price $X implies a NO ask at $(1 − X)
- Arrays are sorted ascending — the **last** element is the best bid
- Prices are FixedPointDollars strings (e.g. `"0.5500"`)

### Market Data Fields
- `last_price_dollars` — most recent trade price
- `yes_bid_dollars` / `yes_ask_dollars` — current best bid/ask
- `volume_fp` — total contracts traded (FixedPointCount string)
- `open_interest_fp` — outstanding contracts
- `status` — lifecycle state: `active`, `closed`, `determined`, `finalized`

### No Server-Side Search
The API has no full-text search endpoint. `search_markets()` fetches all
open markets once (cached) and filters client-side by keyword against
title, subtitle, and event ticker fields.

## Files Created

| File | Purpose |
|------|---------|
| `market_data_client.py` | MarketDataClient class — all discovery/retrieval/analysis methods |
| `test_market_discovery.py` | 8-test validation suite |
| `experiment_1.2_demo.ipynb` | Interactive notebook with DataFrames and visualizations |
| `EXPERIMENT_1.2_SUMMARY.md` | This document |

## Test Suite

| # | Test | What it validates |
|---|------|-------------------|
| 1 | Series & Categories | Can retrieve series and extract distinct categories |
| 2 | Market Discovery | Fetches all open markets, converts to DataFrame |
| 3 | Market Details | Snapshot with price/spread/volume for individual markets |
| 4 | Batch Retrieval | Multiple tickers in a single API call |
| 5 | Orderbook | Retrieves depth, formats bid/ask display |
| 6 | Search | Client-side keyword filtering across market titles |
| 7 | Events | List events and drill into event → markets |
| 8 | Summary Stats | Aggregate statistics across all open markets |

## Running

```bash
# Install new dependency
pip install -r requirements.txt

# Run test suite
python test_market_discovery.py

# Quick smoke test
python market_data_client.py

# Interactive notebook
jupyter notebook experiment_1.2_demo.ipynb
```

## Next Steps (Experiment 1.3+)

- Historical price data and time-series analysis
- Real-time WebSocket streaming for live price updates
- Portfolio tracking and P&L calculations
- AI agent integration — feed market data into decision models
