# Kalshi Agentic Advisor — Capstone Project

## Project Overview

Building an AI-powered agentic advisor for **Kalshi prediction markets** through incremental experiments. The system authenticates with Kalshi's API, discovers and analyzes markets, fetches news, and maps news to markets with relevance scoring. The end goal is an autonomous agent that makes informed trading recommendations.

## Completed Experiments

| # | Name | What it built | Key module |
|---|------|---------------|------------|
| 1.1 | Authentication & Connectivity | RSA-PSS signed auth client with 25/30-min session refresh | `src/kalshi_auth_client.py` |
| 1.2 | Market Discovery & Data | Series/event/market discovery, orderbooks, search, DataFrame conversions | `src/market_data_client.py` |
| 1.3 | Historical Data Access | Candlestick (OHLC) retrieval, trade history, volatility/trend analysis, CSV export | `src/historical_data_client.py` |
| 2.1 | News-to-Market Mapping | Google News RSS fetcher + keyword extraction (regex & spaCy NLP) + relevance scoring | `src/news_aggregator.py`, `src/market_news_mapper.py` |

## Project Structure

```
src/                           # Client library package (relative imports)
  __init__.py                  # Re-exports all public classes
  kalshi_auth_client.py        # Base auth — all other clients build on this
  market_data_client.py        # Market discovery, orderbooks, search
  historical_data_client.py    # Candlesticks, trades, analysis methods
  news_aggregator.py           # Google News RSS + optional NewsAPI
  market_news_mapper.py        # News-to-market mapping with relevance scoring
tests/                         # Test scripts (run directly with python)
  test_sustained_connection.py # Modes: basic / quick / extended
  test_market_discovery.py
  test_historical_data.py
  test_news_mapping.py
notebooks/                     # Jupyter demos for each experiment
docs/                          # Experiment summary write-ups
```

## How to Run

```bash
source .venv/bin/activate
python tests/test_sustained_connection.py basic   # Auth test
python tests/test_market_discovery.py              # Market data test
python tests/test_historical_data.py               # Historical data test
python tests/test_news_mapping.py                  # News mapping test
```

## Coding Standards

### Client Composition

All clients share a single `KalshiAuthClient` instance for credentials. Never create multiple auth clients — pass the existing one:

```python
mdc = MarketDataClient()                          # auto-creates auth
hdc = HistoricalDataClient(auth_client=mdc.auth)  # reuses auth
mapper = MarketNewsMapper(market_client=mdc, news_agg=agg)
```

Constructors accept `Optional` pre-configured clients, falling back to defaults:
```python
def __init__(self, auth_client: Optional[KalshiAuthClient] = None):
    self.auth = auth_client or KalshiAuthClient()
```

### Type Hints

Use comprehensive type hints on all function signatures. Import from `typing`:
```python
from typing import Optional, Dict, List, Union
```

### Error Handling

- Use exception chaining: `raise ConnectionError("msg") from exc`
- Pre-validate inputs before API calls (check for empty tickers, missing keys)
- Log HTTP errors before raising: `logger.error("%s %s → %s: %s", method, url, status, text)`
- Return empty DataFrames/dicts for missing data rather than raising

### Logging

Every module gets its own logger. Use this exact format:
```python
import logging
logger = logging.getLogger("module_name")

# In if __name__ == "__main__" blocks:
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
)
```

### Docstrings

Use NumPy-style with Parameters and Returns sections:
```python
def get_candlesticks(self, ticker: str, interval: str = "1h") -> pd.DataFrame:
    """Retrieve candlestick (OHLC) data for a single market.

    Parameters
    ----------
    ticker : str
        Market ticker.
    interval : str
        ``"1m"``, ``"1h"`` (default), or ``"1d"``.

    Returns a DataFrame with columns:
        timestamp, open, high, low, close, mean, volume,
        open_interest, yes_bid_close, yes_ask_close
    """
```

### Code Organization

Organize modules with 80-char dashed section headers:
```python
# ---------------------------------------------------------------------------
# Section Name
# ---------------------------------------------------------------------------
```

- Constants at module top in `UPPER_CASE`
- Private methods prefixed with single underscore `_method()`
- Every class gets a `__repr__` returning `<ClassName key=val state>`
- Every src module gets an `if __name__ == "__main__"` smoke test block

### Environment Variables

Load via `python-dotenv`. Required vars:
- `KALSHI_API_KEY_ID` — API key ID from Kalshi
- `KALSHI_PRIVATE_KEY_PATH` — path to PEM file (default: `./kalshi-key.pem`)
- `KALSHI_ENV` — `demo` or `production`
- `NEWSAPI_KEY` — optional, for NewsAPI source

## Common Patterns

### API Calls

All HTTP requests go through `KalshiAuthClient._request()` which handles auth headers and session refresh automatically:
```python
resp = self.auth._request("GET", "/markets", params={"limit": 100, "status": "open"})
data = resp.json()
markets = data.get("markets", [])
```

### Pagination

Cursor-based pagination with a `max_pages` safety limit:
```python
markets, cursor = [], None
for _ in range(max_pages):
    page = self.get_markets(limit=1000, cursor=cursor, status=status)
    markets.extend(page.get("markets", []))
    cursor = page.get("cursor")
    if not cursor:
        break
```

### Caching

In-memory TTL cache using `(timestamp, data)` tuples:
```python
self._cache: Dict[str, tuple] = {}
self._cache_ttl = cache_ttl_sec

def _cache_get(self, key: str):
    if key in self._cache:
        ts, data = self._cache[key]
        if time.time() - ts < self._cache_ttl:
            return data
    return None

def _cache_set(self, key: str, data):
    self._cache[key] = (time.time(), data)
```

Cache keys use colon-separated format: `"all_markets:open:None"`.

### DataFrame Conversions

Convert API responses to DataFrames with derived columns:
- Use `_fp()` helper to convert FixedPoint dollar strings to floats
- Auto-compute `spread` and `midpoint` for market data
- Auto-compute `change`, `change_pct`, `cum_return` for price history
- Round numeric values to 4 decimal places

### Test Structure

Tests use ANSI-colored output, not pytest assertions:
```python
def test_feature(client) -> bool:
    _header("Test N: Feature Name")
    try:
        result = client.some_method()
        _ok("Feature works")
        return True
    except Exception as exc:
        _fail(f"Feature failed: {exc}")
        return False
```

Main loop accumulates pass/fail counts and exits with `sys.exit(0 if failed == 0 else 1)`.

### Notebook Imports

Notebooks change the working directory to the project root so that `.env` and credential files resolve correctly, then add it to `sys.path`:
```python
import sys, os
os.chdir(os.path.join(os.path.dirname("__file__"), ".."))
sys.path.insert(0, os.getcwd())
from src.market_data_client import MarketDataClient
```
