# Experiment 1.3 — Historical Data Access

## Objective

Build a historical data pipeline for Kalshi prediction markets that retrieves
candlestick (OHLC) data, trade history, and computes analytical metrics
(volatility, trends, liquidity) to support agent backtesting.

## Architecture

```
┌────────────────────────────────────────────────────────────────┐
│                   HistoricalDataClient                          │
│                                                                │
│  Retrieval              Analysis              Storage          │
│  ─────────              ────────              ───────          │
│  get_candlesticks()     calculate_price_changes()  export_csv()│
│  get_price_history()    calculate_volatility()     load_csv()  │
│  get_multiple_candles() identify_price_trends()                │
│  get_trades()           analyze_liquidity()                    │
│  get_trade_volume()                                            │
│                                                                │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │              KalshiAuthClient (Exp 1.1)                  │  │
│  └──────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────┘
```

## API Endpoints Used

| Endpoint | Purpose |
|----------|---------|
| `GET /markets/candlesticks` | Batch OHLC data (up to 100 tickers, 10k candles) |
| `GET /series/{s}/markets/{t}/candlesticks` | Single-market OHLC (needs series ticker) |
| `GET /markets/trades` | Public trade history with pagination |

## Candlestick Intervals

| API value | Label | Use case |
|-----------|-------|----------|
| 1 | `1m` | Intraday micro-patterns |
| 60 | `1h` | Intraday trends, typical analysis |
| 1440 | `1d` | Multi-day/week trends, backtesting |

## Key Findings

### Data Structure
- Each candle contains three OHLC sub-objects: `price` (trades), `yes_bid`, `yes_ask`
- The `price` fields are **null when no trades occurred** in the period
- `yes_bid` / `yes_ask` are populated even without trades (quote data)
- All dollar values are FixedPointDollars strings (e.g. `"0.5500"`)

### Data Availability
- High-volume markets have dense historical data (few gaps)
- Low-volume / short-lived markets (daily binaries) have sparse or no trade data
- The batch endpoint is preferred — doesn't require knowing the series ticker
- Max 10,000 total candles per batch call

### Limitations
- No explicit API for "how far back does data go" — must probe
- Many candle periods have null trade prices (no activity)
- Short-lived event markets limit lookback depth
- 1-minute candles generate large datasets quickly

## Files

| File | Purpose |
|------|---------|
| `historical_data_client.py` | HistoricalDataClient — retrieval, analysis, caching |
| `test_historical_data.py` | 9-test validation suite |
| `experiment_1.3_demo.ipynb` | Interactive notebook with visualizations |
| `EXPERIMENT_1.3_SUMMARY.md` | This document |

## Test Suite

| # | Test | Validates |
|---|------|-----------|
| 1 | Candlestick retrieval | Hourly candles for multiple markets |
| 2 | Daily candlesticks | 30-day daily OHLC |
| 3 | Batch candlesticks | Multi-market batch retrieval |
| 4 | Trade history | Public trade records with pagination |
| 5 | Price changes | Deltas, percent changes, cumulative returns |
| 6 | Volatility | Std dev, range, max drawdown |
| 7 | Trend identification | Up/down/sideways classification |
| 8 | Liquidity analysis | Volume-based activity assessment |
| 9 | CSV export/import | Data persistence round-trip |

## Running

```bash
python test_historical_data.py          # Full test suite
python historical_data_client.py        # Quick smoke test
jupyter notebook experiment_1.3_demo.ipynb  # Interactive analysis
```

## Recommendations for Agent Development

1. **Focus on liquid markets** — sparse data makes backtesting unreliable
2. **Use hourly candles** as the default — good balance of granularity and density
3. **Cache to CSV** before running backtests to avoid API rate limits
4. **Bid/ask OHLC** provides signal even in zero-trade periods (market sentiment)
5. **Volume spikes** often correlate with news events — useful feature for the agent
