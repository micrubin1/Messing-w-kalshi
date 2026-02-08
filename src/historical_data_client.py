"""
Historical Data Client — Experiment 1.3
========================================
Retrieves and analyses historical price data (candlesticks) and trade
history from the Kalshi API.  Builds on KalshiAuthClient (Exp 1.1)
and can be used alongside MarketDataClient (Exp 1.2).

Candlestick data
----------------
Each candlestick contains:

    • ``end_period_ts`` — Unix timestamp marking the end of the period.
    • ``price`` — OHLC of actual trade prices during the period.
      All fields are **nullable** (``None`` when no trades occurred).
    • ``yes_bid`` / ``yes_ask`` — OHLC of best bid/ask quotes.
    • ``volume`` / ``open_interest`` — contracts traded / outstanding.

The API supports three intervals:

    ========  ====================
    Minutes   Label used here
    ========  ====================
    1         ``"1m"``
    60        ``"1h"``
    1440      ``"1d"``
    ========  ====================

Batch endpoint
--------------
``GET /markets/candlesticks`` accepts up to 100 tickers at once
(max 10 000 candlesticks total), so we prefer this over the
single-market endpoint which requires knowing the ``series_ticker``.
"""

import csv
import datetime
import logging
import os
import time
from typing import Dict, List, Optional, Union

import pandas as pd

from .kalshi_auth_client import KalshiAuthClient

logger = logging.getLogger("historical_data_client")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Map human-readable interval labels to the API's minute-based values
INTERVAL_MAP = {
    "1m": 1,
    "1h": 60,
    "1d": 1440,
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fp(value) -> Optional[float]:
    """FixedPoint string → float, or passthrough numeric.  None on failure."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _ts(dt: Union[str, datetime.datetime, int, float]) -> int:
    """Coerce various date representations to a Unix timestamp (seconds)."""
    if isinstance(dt, (int, float)):
        return int(dt)
    if isinstance(dt, str):
        dt = datetime.datetime.fromisoformat(dt)
    return int(dt.timestamp())


def _ago(days: int = 30) -> int:
    """Unix timestamp for *days* ago from now."""
    return int(time.time()) - days * 86400


def _now() -> int:
    return int(time.time())


# ---------------------------------------------------------------------------
# Main client
# ---------------------------------------------------------------------------

class HistoricalDataClient:
    """Client for retrieving and analysing historical Kalshi market data.

    Parameters
    ----------
    auth_client : KalshiAuthClient, optional
        Authenticated client.  Created from ``.env`` if not provided.
    cache_dir : str, optional
        Directory for CSV cache files.  Defaults to ``./data_cache``.
    """

    def __init__(
        self,
        auth_client: Optional[KalshiAuthClient] = None,
        cache_dir: str = "./data_cache",
    ):
        self.auth = auth_client or KalshiAuthClient()
        self.cache_dir = cache_dir
        self._mem_cache: Dict[str, tuple] = {}   # key → (ts, data)
        self._mem_ttl = 120  # seconds

    # ---- in-memory cache ----

    def _mcache_get(self, key: str):
        if key in self._mem_cache:
            ts, data = self._mem_cache[key]
            if time.time() - ts < self._mem_ttl:
                return data
        return None

    def _mcache_set(self, key: str, data):
        self._mem_cache[key] = (time.time(), data)

    # ------------------------------------------------------------------
    # Candlestick retrieval
    # ------------------------------------------------------------------

    def get_candlesticks(
        self,
        ticker: str,
        start: Union[str, datetime.datetime, int, None] = None,
        end: Union[str, datetime.datetime, int, None] = None,
        interval: str = "1h",
    ) -> pd.DataFrame:
        """Retrieve candlestick (OHLC) data for a single market.

        Parameters
        ----------
        ticker : str
            Market ticker.
        start : datetime-like, optional
            Start of range.  Defaults to 30 days ago.
        end : datetime-like, optional
            End of range.  Defaults to now.
        interval : str
            ``"1m"``, ``"1h"`` (default), or ``"1d"``.

        Returns a DataFrame with columns:
            timestamp, open, high, low, close, mean, volume,
            open_interest, yes_bid_close, yes_ask_close
        """
        start_ts = _ts(start) if start else _ago(30)
        end_ts = _ts(end) if end else _now()
        period = INTERVAL_MAP.get(interval)
        if period is None:
            raise ValueError(
                f"Unknown interval '{interval}'. Use one of: {list(INTERVAL_MAP)}"
            )

        cache_key = f"candle:{ticker}:{start_ts}:{end_ts}:{period}"
        cached = self._mcache_get(cache_key)
        if cached is not None:
            return cached

        # Use the batch endpoint (doesn't require series_ticker)
        params = {
            "market_tickers": ticker,
            "start_ts": start_ts,
            "end_ts": end_ts,
            "period_interval": period,
        }
        resp = self.auth._request("GET", "/markets/candlesticks", params=params)
        data = resp.json()

        # The batch endpoint returns {"markets": [{"market_ticker": ..., "candlesticks": [...]}]}
        candles_raw = []
        for mkt in data.get("markets", []):
            if mkt.get("market_ticker") == ticker:
                candles_raw = mkt.get("candlesticks", [])
                break

        df = self._candles_to_df(candles_raw)
        self._mcache_set(cache_key, df)
        return df

    def get_multiple_candlesticks(
        self,
        tickers: List[str],
        start: Union[str, datetime.datetime, int, None] = None,
        end: Union[str, datetime.datetime, int, None] = None,
        interval: str = "1h",
        days: Optional[int] = None,
    ) -> Dict[str, pd.DataFrame]:
        """Batch-retrieve candlesticks for up to 100 markets at once.

        Pass either ``start``/``end`` or ``days`` (shorthand for
        "last N days until now").

        Returns a dict mapping each ticker to its DataFrame.
        """
        if not tickers:
            return {}
        if days is not None:
            start_ts = _ago(days)
            end_ts = _now()
        else:
            start_ts = _ts(start) if start else _ago(30)
            end_ts = _ts(end) if end else _now()
        period = INTERVAL_MAP.get(interval, 60)

        # API allows max 100 tickers per call
        result: Dict[str, pd.DataFrame] = {}
        for i in range(0, len(tickers), 100):
            batch = tickers[i : i + 100]
            params = {
                "market_tickers": ",".join(batch),
                "start_ts": start_ts,
                "end_ts": end_ts,
                "period_interval": period,
            }
            resp = self.auth._request("GET", "/markets/candlesticks", params=params)
            data = resp.json()
            for mkt in data.get("markets", []):
                t = mkt.get("market_ticker", "")
                result[t] = self._candles_to_df(mkt.get("candlesticks", []))

        return result

    def get_price_history(
        self,
        ticker: str,
        days: int = 30,
        interval: str = "1h",
    ) -> pd.DataFrame:
        """Convenience: get candlestick data for the last *days* days."""
        return self.get_candlesticks(
            ticker,
            start=_ago(days),
            end=_now(),
            interval=interval,
        )

    # ------------------------------------------------------------------
    # Trade history
    # ------------------------------------------------------------------

    def get_trades(
        self,
        ticker: str,
        limit: int = 1000,
        start: Union[str, datetime.datetime, int, None] = None,
        end: Union[str, datetime.datetime, int, None] = None,
        max_pages: int = 10,
    ) -> pd.DataFrame:
        """Retrieve public trade history for a market.

        Automatically paginates up to *max_pages* pages.

        Returns a DataFrame with columns:
            trade_id, ticker, yes_price, no_price, quantity,
            taker_side, timestamp
        """
        params: dict = {"ticker": ticker, "limit": min(limit, 1000)}
        if start:
            params["min_ts"] = _ts(start)
        if end:
            params["max_ts"] = _ts(end)

        all_trades: list = []
        for _ in range(max_pages):
            resp = self.auth._request("GET", "/markets/trades", params=params)
            data = resp.json()
            trades = data.get("trades", [])
            all_trades.extend(trades)
            cursor = data.get("cursor")
            if not cursor or len(trades) == 0:
                break
            params["cursor"] = cursor

        return self._trades_to_df(all_trades)

    def get_trade_volume_series(
        self,
        ticker: str,
        days: int = 30,
        interval: str = "1h",
    ) -> pd.DataFrame:
        """Volume time-series extracted from candlestick data."""
        df = self.get_price_history(ticker, days=days, interval=interval)
        if df.empty:
            return df
        return df[["timestamp", "volume"]].copy()

    # ------------------------------------------------------------------
    # Analysis helpers
    # ------------------------------------------------------------------

    def calculate_price_changes(
        self,
        ticker: str,
        days: int = 30,
        interval: str = "1d",
    ) -> pd.DataFrame:
        """Add price-change columns to candlestick data.

        Added columns: ``change`` (absolute), ``change_pct`` (percent),
        ``cum_return`` (cumulative return from first observation).
        """
        df = self.get_price_history(ticker, days=days, interval=interval)
        if df.empty or "close" not in df.columns:
            return df

        df = df.dropna(subset=["close"]).copy()
        df["change"] = df["close"].diff()
        df["change_pct"] = df["close"].pct_change() * 100
        first_price = df["close"].iloc[0]
        if first_price and first_price != 0:
            df["cum_return"] = ((df["close"] / first_price) - 1) * 100
        else:
            df["cum_return"] = 0.0
        return df

    def calculate_volatility(
        self,
        ticker: str,
        days: int = 30,
        interval: str = "1d",
    ) -> dict:
        """Basic volatility metrics for a market.

        Returns dict with: std_dev, range, avg_daily_change,
        max_drawdown, plus the underlying price stats.
        """
        df = self.calculate_price_changes(ticker, days=days, interval=interval)
        if df.empty or "close" not in df.columns or df["close"].dropna().empty:
            return {"ticker": ticker, "data_points": 0}

        closes = df["close"].dropna()
        changes = df["change"].dropna()

        high = closes.max()
        low = closes.min()
        # Max drawdown: largest peak-to-trough decline
        cummax = closes.cummax()
        drawdown = (closes - cummax)
        max_dd = drawdown.min()

        return {
            "ticker": ticker,
            "data_points": len(closes),
            "first_price": round(closes.iloc[0], 4),
            "last_price": round(closes.iloc[-1], 4),
            "min_price": round(low, 4),
            "max_price": round(high, 4),
            "price_range": round(high - low, 4),
            "std_dev": round(closes.std(), 4),
            "avg_change": round(changes.mean(), 4) if len(changes) > 0 else 0,
            "avg_abs_change": round(changes.abs().mean(), 4) if len(changes) > 0 else 0,
            "max_drawdown": round(max_dd, 4),
            "total_volume": df["volume"].sum() if "volume" in df else 0,
        }

    def identify_price_trends(
        self,
        ticker: str,
        days: int = 30,
        interval: str = "1d",
    ) -> dict:
        """Simple trend identification using price direction.

        Returns overall trend direction, streak info, and
        percentage of up vs down periods.
        """
        df = self.calculate_price_changes(ticker, days=days, interval=interval)
        if df.empty or "change" not in df.columns:
            return {"ticker": ticker, "trend": "insufficient_data"}

        changes = df["change"].dropna()
        if len(changes) < 2:
            return {"ticker": ticker, "trend": "insufficient_data"}

        up = (changes > 0).sum()
        down = (changes < 0).sum()
        flat = (changes == 0).sum()
        total = len(changes)

        # Overall direction based on first vs last close
        closes = df["close"].dropna()
        net_change = closes.iloc[-1] - closes.iloc[0]

        if net_change > 0.02:
            trend = "uptrend"
        elif net_change < -0.02:
            trend = "downtrend"
        else:
            trend = "sideways"

        return {
            "ticker": ticker,
            "trend": trend,
            "net_change": round(net_change, 4),
            "periods_up": int(up),
            "periods_down": int(down),
            "periods_flat": int(flat),
            "up_pct": round(up / total * 100, 1) if total else 0,
            "data_points": total,
        }

    def analyze_liquidity(
        self,
        ticker: str,
        days: int = 30,
    ) -> dict:
        """Assess market liquidity from trade and volume data."""
        df = self.get_price_history(ticker, days=days, interval="1d")
        if df.empty:
            return {"ticker": ticker, "assessment": "no_data"}

        vol = df["volume"].dropna()
        total_vol = vol.sum()
        avg_daily_vol = vol.mean() if len(vol) > 0 else 0
        active_days = (vol > 0).sum()
        total_days = len(vol)

        if avg_daily_vol > 1000:
            assessment = "high"
        elif avg_daily_vol > 100:
            assessment = "medium"
        elif avg_daily_vol > 0:
            assessment = "low"
        else:
            assessment = "inactive"

        return {
            "ticker": ticker,
            "total_volume": float(total_vol),
            "avg_daily_volume": round(float(avg_daily_vol), 1),
            "active_days": int(active_days),
            "total_days": int(total_days),
            "activity_pct": round(active_days / total_days * 100, 1) if total_days else 0,
            "assessment": assessment,
        }

    # ------------------------------------------------------------------
    # CSV export / import
    # ------------------------------------------------------------------

    def export_to_csv(
        self,
        df: pd.DataFrame,
        filename: str,
    ) -> str:
        """Save a DataFrame to CSV in the cache directory.

        Returns the full file path.
        """
        os.makedirs(self.cache_dir, exist_ok=True)
        path = os.path.join(self.cache_dir, filename)
        df.to_csv(path, index=False)
        logger.info("Exported %d rows to %s", len(df), path)
        return path

    def load_from_csv(self, filename: str) -> pd.DataFrame:
        """Load a previously exported CSV."""
        path = os.path.join(self.cache_dir, filename)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Cache file not found: {path}")
        df = pd.read_csv(path, parse_dates=["timestamp"])
        return df

    # ------------------------------------------------------------------
    # Internal: parse API responses into DataFrames
    # ------------------------------------------------------------------

    def _candles_to_df(self, candles: list) -> pd.DataFrame:
        """Convert raw candlestick dicts to a clean DataFrame."""
        if not candles:
            return pd.DataFrame()

        rows = []
        for c in candles:
            price = c.get("price") or {}
            yes_bid = c.get("yes_bid") or {}
            yes_ask = c.get("yes_ask") or {}

            rows.append({
                "timestamp": pd.to_datetime(
                    c["end_period_ts"], unit="s", utc=True,
                ),
                "open": _fp(price.get("open_dollars")),
                "high": _fp(price.get("high_dollars")),
                "low": _fp(price.get("low_dollars")),
                "close": _fp(price.get("close_dollars")),
                "mean": _fp(price.get("mean_dollars")),
                "volume": _fp(c.get("volume_fp")),
                "open_interest": _fp(c.get("open_interest_fp")),
                "yes_bid_close": _fp(yes_bid.get("close_dollars")),
                "yes_ask_close": _fp(yes_ask.get("close_dollars")),
            })

        df = pd.DataFrame(rows)
        df.sort_values("timestamp", inplace=True)
        df.reset_index(drop=True, inplace=True)
        return df

    def _trades_to_df(self, trades: list) -> pd.DataFrame:
        """Convert raw trade dicts to a clean DataFrame."""
        if not trades:
            return pd.DataFrame()

        rows = []
        for t in trades:
            rows.append({
                "trade_id": t.get("trade_id"),
                "ticker": t.get("ticker"),
                "yes_price": _fp(t.get("yes_price_dollars")),
                "no_price": _fp(t.get("no_price_dollars")),
                "quantity": _fp(t.get("count_fp")),
                "taker_side": t.get("taker_side"),
                "timestamp": pd.to_datetime(t.get("created_time"), utc=True),
            })

        df = pd.DataFrame(rows)
        df.sort_values("timestamp", inplace=True)
        df.reset_index(drop=True, inplace=True)
        return df

    # ------------------------------------------------------------------
    # Repr
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return f"<HistoricalDataClient via {self.auth!r}>"


# ---------------------------------------------------------------------------
# Quick smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    )

    from .market_data_client import MarketDataClient

    print("=" * 60)
    print("Historical Data Client — Quick Smoke Test")
    print("=" * 60)

    # Find a liquid market to test with
    mdc = MarketDataClient()
    all_mkts = mdc.get_all_markets(status="open")
    df_mkts = mdc.markets_to_df(all_mkts)
    top = df_mkts.nlargest(1, "volume")
    ticker = top["ticker"].iloc[0]
    print(f"\nUsing most-traded market: {ticker}")

    hdc = HistoricalDataClient(auth_client=mdc.auth)

    # Candlesticks
    candles = hdc.get_price_history(ticker, days=7, interval="1h")
    print(f"\n7-day hourly candles: {len(candles)} rows")
    if not candles.empty:
        print(candles[["timestamp", "close", "volume"]].tail())

    # Volatility
    vol = hdc.calculate_volatility(ticker, days=7, interval="1h")
    print(f"\nVolatility: {vol}")

    # Trend
    trend = hdc.identify_price_trends(ticker, days=7, interval="1h")
    print(f"Trend:      {trend}")

    print("\n✓ Smoke test complete")
