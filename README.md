# Experiment 1.1 — Authentication & Basic Connectivity

A Python authentication client for the **Kalshi prediction markets API** that
maintains a stable connection with automatic session refresh.

## Architecture

```
┌──────────────────────────────────────────────────────┐
│                  KalshiAuthClient                     │
│                                                      │
│  ┌────────────────┐   ┌──────────────────────────┐   │
│  │  RSA-PSS       │   │  Session Manager         │   │
│  │  Per-Request    │   │                          │   │
│  │  Signing        │   │  • Created-at timestamp  │   │
│  │                 │   │  • 30-min lifetime        │   │
│  │  KALSHI-ACCESS- │   │  • 25-min refresh gate   │   │
│  │  KEY / TIMESTAMP│   │  • Auto re-validate      │   │
│  │  / SIGNATURE    │   │                          │   │
│  └────────────────┘   └──────────────────────────┘   │
│                                                      │
│  Public methods:                                     │
│    get_exchange_status()   get_balance()              │
│    health_check()          get_markets()              │
│    session_info()          get_positions()            │
└──────────────────────────────────────────────────────┘
```

### How Authentication Works

Kalshi's v2 API uses **per-request RSA-PSS signing** — every HTTP request
carries three headers computed from your API key ID and private key:

| Header | Value |
|--------|-------|
| `KALSHI-ACCESS-KEY` | Your API key ID |
| `KALSHI-ACCESS-TIMESTAMP` | Current time (ms since epoch) |
| `KALSHI-ACCESS-SIGNATURE` | `base64(RSA-PSS-Sign(timestamp + method + path))` |

There is no server-issued bearer token. Each call is independently authenticated.

### Session Refresh Logic

To demonstrate token-lifecycle management (the Experiment 1.1 requirement),
the client wraps the stateless signing in a **session-management layer**:

1. A logical session starts when `authenticate()` succeeds.
2. At **25 minutes** (`REFRESH_THRESHOLD_SEC`) the session is proactively
   refreshed by making a lightweight validation call.
3. At **30 minutes** (`SESSION_LIFETIME_SEC`) the session is considered
   expired and triggers a full re-authentication.
4. All of this happens transparently — callers just call API methods.

## Setup

### 1. Clone & install dependencies

```bash
cd experimenting-w-kalshi-api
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
from src import KalshiAuthClient

client = KalshiAuthClient()           # reads .env, connects automatically

status = client.get_exchange_status()  # {'exchange_active': True, ...}
balance = client.get_balance_dollars() # 1000.00
health = client.health_check()         # {'status': 'healthy', ...}
info = client.session_info()           # session timing snapshot
```

### Quick smoke test

```bash
python -m src.kalshi_auth_client
```

### Sustained connection tests

```bash
# Basic — single auth + a few API calls (~10s)
python tests/test_sustained_connection.py basic

# Quick — 5-minute stability test, checks every 30s
python tests/test_sustained_connection.py quick

# Extended — 2-hour endurance test, exercises the session refresh cycle
python tests/test_sustained_connection.py extended
```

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

## Environments

| Environment | Base URL |
|-------------|----------|
| Demo | `https://demo-api.kalshi.co/trade-api/v2` |
| Production | `https://api.elections.kalshi.com/trade-api/v2` |

Set `KALSHI_ENV=demo` or `KALSHI_ENV=production` in your `.env`.
Demo credentials and production credentials are separate — keys from one
environment will not work in the other.
