# Kalshi Prediction Markets — API Exploration

A Python toolkit for the **Kalshi prediction markets API**, built incrementally
through a series of experiments. Covers authentication, market discovery,
historical data analysis, news aggregation, and news-to-market mapping.

## Experiments Completed

| # | Experiment | What it builds | Key files |
|---|-----------|----------------|-----------|
| 1.1 | **Authentication & Connectivity** | RSA-PSS signed auth client with automatic session refresh | `src/kalshi_auth_client.py` |
| 1.2 | **Market Discovery & Data Extraction** | Market/event/series discovery, orderbooks, search, DataFrames | `src/market_data_client.py` |
| 1.3 | **Historical Data Access** | Candlestick (OHLC) retrieval, trade history, volatility & trend analysis | `src/historical_data_client.py` |
| 2.1 | **News-to-Market Mapping** | Google News RSS fetcher + keyword-based relevance scoring to match articles to markets | `src/news_aggregator.py`, `src/market_news_mapper.py` |

Detailed write-ups for each experiment are in the [`docs/`](docs/) folder.

## Project Structure

```
├── src/                           # Client library package
│   ├── __init__.py                # Re-exports all public classes
│   ├── kalshi_auth_client.py      # Auth, signing, session refresh
│   ├── market_data_client.py      # Market discovery & data
│   ├── historical_data_client.py  # Candlesticks, trades, analysis
│   ├── news_aggregator.py         # Google News RSS fetcher
│   └── market_news_mapper.py      # News-to-market mapping
├── tests/                         # Test scripts
│   ├── test_sustained_connection.py
│   ├── test_market_discovery.py
│   ├── test_historical_data.py
│   └── test_news_mapping.py
├── notebooks/                     # Jupyter experiment notebooks
│   ├── experiment_1.2_demo.ipynb
│   ├── experiment_1.3_demo.ipynb
│   └── experiment_2.1_demo.ipynb
├── docs/                          # Experiment summaries
│   ├── EXPERIMENT_1.2_SUMMARY.md
│   ├── EXPERIMENT_1.3_SUMMARY.md
│   └── EXPERIMENT_2.1_SUMMARY.md
├── .env.example
├── .gitignore
├── README.md
└── requirements.txt
```

## Setup

### 1. Clone & install dependencies

```bash
git clone https://github.com/micrubin1/Messing-w-kalshi.git
cd Messing-w-kalshi
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Get your Kalshi API key

1. Go to <https://demo.kalshi.co> (demo) or <https://kalshi.com> (production).
2. Navigate to **Account > Profile > API Keys**.
3. Click **Create New API Key**.
4. Save the **Key ID** and download the **private key PEM file**.

### 3. Configure credentials

```bash
cp .env.example .env
```

Edit `.env`:

```
KALSHI_API_KEY_ID=<your key ID>
KALSHI_PRIVATE_KEY_PATH=./kalshi-key.pem
KALSHI_ENV=demo
```

Place your PEM file (e.g. `kalshi-key.pem`) in the project root. It is
git-ignored automatically.

## Usage

### As a library

```python
from src import KalshiAuthClient, MarketDataClient, HistoricalDataClient

# Authenticate
client = KalshiAuthClient()

# Discover markets
mdc = MarketDataClient()
markets = mdc.get_all_markets(status="open")
df = mdc.markets_to_df(markets)

# Historical analysis
hdc = HistoricalDataClient(auth_client=mdc.auth)
candles = hdc.get_price_history("KXBTC-26FEB0901-T79249.99", days=7, interval="1h")
volatility = hdc.calculate_volatility("KXBTC-26FEB0901-T79249.99", days=30)

# News-to-market mapping
from src import NewsAggregator, MarketNewsMapper

agg = NewsAggregator()
mapper = MarketNewsMapper(market_client=mdc, news_agg=agg)
mappings = mapper.map_news_to_markets(markets[:10], days_back=7)
```

### Running tests

```bash
# Sustained connection (basic / quick / extended)
python tests/test_sustained_connection.py basic

# Market discovery
python tests/test_market_discovery.py

# Historical data
python tests/test_historical_data.py

# News-to-market mapping
python tests/test_news_mapping.py
```

### Jupyter notebooks

```bash
cd notebooks
jupyter notebook
```

Each notebook is a self-contained demo for its experiment (1.2, 1.3, 2.1).

## Environments

| Environment | Base URL |
|-------------|----------|
| Demo | `https://demo-api.kalshi.co/trade-api/v2` |
| Production | `https://api.elections.kalshi.com/trade-api/v2` |

Set `KALSHI_ENV=demo` or `KALSHI_ENV=production` in your `.env`.
Demo credentials and production credentials are separate — keys from one
environment will not work in the other.
