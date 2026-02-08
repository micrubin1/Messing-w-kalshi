"""
Market Data Client — Experiment 1.2
====================================
Builds on top of KalshiAuthClient (Experiment 1.1) to provide market
discovery, data retrieval, orderbook access, and DataFrame conversions.

Kalshi hierarchy
----------------
    Series  →  Events  →  Markets
    e.g. "NYC Temperature" → "Will NYC hit 90°F in July?" → individual
    yes/no contracts at specific strike values.

Key design notes
----------------
- All dollar amounts from the API arrive as FixedPointDollars strings
  (e.g. ``"0.5500"``).  This client converts them to Python floats for
  easy analysis.
- Orderbook arrays are sorted ascending by price; the **last** element
  is the best (highest) bid.  Only bids are returned — in a binary
  market a YES bid at $X is equivalent to a NO ask at $(1 − X).
- A lightweight in-memory cache avoids redundant API calls when the
  same data is requested within ``cache_ttl_sec`` seconds.
"""

import logging
import time
from typing import Dict, List, Optional

import pandas as pd

from .kalshi_auth_client import KalshiAuthClient

logger = logging.getLogger("market_data_client")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fp(value) -> Optional[float]:
    """Convert a FixedPointDollars/FixedPointCount string to float, or
    pass through numeric types.  Returns None on failure."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Main client
# ---------------------------------------------------------------------------

class MarketDataClient:
    """High-level client for Kalshi market discovery and data retrieval.

    Parameters
    ----------
    auth_client : KalshiAuthClient, optional
        An already-authenticated client.  If *None*, one is created
        automatically from the ``.env`` configuration.
    cache_ttl_sec : int
        How long cached responses remain valid (default 60 s).
    """

    def __init__(
        self,
        auth_client: Optional[KalshiAuthClient] = None,
        cache_ttl_sec: int = 60,
    ):
        self.auth = auth_client or KalshiAuthClient()
        self._cache: Dict[str, tuple] = {}   # key → (timestamp, data)
        self._cache_ttl = cache_ttl_sec

    # ---- caching ----

    def _cache_get(self, key: str):
        """Return cached value if still fresh, else None."""
        if key in self._cache:
            ts, data = self._cache[key]
            if time.time() - ts < self._cache_ttl:
                return data
        return None

    def _cache_set(self, key: str, data):
        self._cache[key] = (time.time(), data)

    def clear_cache(self):
        """Drop all cached data."""
        self._cache.clear()

    # ------------------------------------------------------------------
    # Series (top-level grouping)
    # ------------------------------------------------------------------

    def get_series(self, category: Optional[str] = None,
                   tags: Optional[str] = None) -> List[dict]:
        """Retrieve available series, optionally filtered by category/tags."""
        params = {}
        if category:
            params["category"] = category
        if tags:
            params["tags"] = tags
        resp = self.auth._request("GET", "/series", params=params)
        return resp.json().get("series", [])

    def get_series_detail(self, series_ticker: str) -> dict:
        """Get full details for a single series."""
        resp = self.auth._request("GET", f"/series/{series_ticker}")
        return resp.json().get("series", {})

    def get_series_categories(self) -> List[str]:
        """Return the distinct category strings across all series."""
        cache_key = "series_categories"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached
        all_series = self.get_series()
        categories = sorted({s.get("category", "") for s in all_series} - {""})
        self._cache_set(cache_key, categories)
        return categories

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def get_events(
        self,
        limit: int = 100,
        cursor: Optional[str] = None,
        status: Optional[str] = None,
        series_ticker: Optional[str] = None,
        with_nested_markets: bool = False,
    ) -> dict:
        """Fetch a page of events.

        Returns the raw response dict with keys ``events`` and ``cursor``.
        """
        params: dict = {"limit": min(limit, 200)}
        if cursor:
            params["cursor"] = cursor
        if status:
            params["status"] = status
        if series_ticker:
            params["series_ticker"] = series_ticker
        if with_nested_markets:
            params["with_nested_markets"] = "true"
        resp = self.auth._request("GET", "/events", params=params)
        return resp.json()

    def get_event_detail(self, event_ticker: str,
                         with_nested_markets: bool = True) -> dict:
        """Get full details for a single event, optionally with its markets."""
        params = {}
        if with_nested_markets:
            params["with_nested_markets"] = "true"
        resp = self.auth._request(
            "GET", f"/events/{event_ticker}", params=params,
        )
        return resp.json()

    # ------------------------------------------------------------------
    # Markets — discovery
    # ------------------------------------------------------------------

    def get_markets(
        self,
        limit: int = 100,
        cursor: Optional[str] = None,
        status: Optional[str] = None,
        event_ticker: Optional[str] = None,
        series_ticker: Optional[str] = None,
        tickers: Optional[List[str]] = None,
    ) -> dict:
        """Fetch a page of markets with optional filters.

        Parameters
        ----------
        status : str, optional
            One of ``"unopened"``, ``"open"``, ``"closed"``, ``"settled"``.
        tickers : list[str], optional
            Retrieve specific market tickers (comma-joined internally).

        Returns ``{"markets": [...], "cursor": "..."}``
        """
        params: dict = {"limit": min(limit, 1000)}
        if cursor:
            params["cursor"] = cursor
        if status:
            params["status"] = status
        if event_ticker:
            params["event_ticker"] = event_ticker
        if series_ticker:
            params["series_ticker"] = series_ticker
        if tickers:
            params["tickers"] = ",".join(tickers)
        resp = self.auth._request("GET", "/markets", params=params)
        return resp.json()

    def get_all_markets(
        self,
        status: Optional[str] = "open",
        series_ticker: Optional[str] = None,
        max_pages: int = 50,
    ) -> List[dict]:
        """Page through all markets matching the filters.

        Returns a flat list of Market dicts.  Stops after *max_pages*
        pages to avoid runaway pagination.
        """
        cache_key = f"all_markets:{status}:{series_ticker}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        markets: List[dict] = []
        cursor = None
        for _ in range(max_pages):
            page = self.get_markets(
                limit=1000, cursor=cursor,
                status=status, series_ticker=series_ticker,
            )
            markets.extend(page.get("markets", []))
            cursor = page.get("cursor")
            if not cursor:
                break

        self._cache_set(cache_key, markets)
        return markets

    def search_markets(self, keyword: str, status: str = "open") -> List[dict]:
        """Client-side keyword search over market titles.

        The Kalshi API has no server-side full-text search, so we fetch
        all open markets and filter locally.
        """
        keyword_lower = keyword.lower()
        all_mkts = self.get_all_markets(status=status)
        return [
            m for m in all_mkts
            if keyword_lower in (m.get("title") or "").lower()
            or keyword_lower in (m.get("yes_sub_title") or "").lower()
            or keyword_lower in (m.get("no_sub_title") or "").lower()
            or keyword_lower in (m.get("event_ticker") or "").lower()
        ]

    # ------------------------------------------------------------------
    # Markets — single-market detail
    # ------------------------------------------------------------------

    def get_market_details(self, ticker: str) -> dict:
        """Full detail for a single market."""
        resp = self.auth._request("GET", f"/markets/{ticker}")
        return resp.json().get("market", {})

    def get_market_snapshot(self, ticker: str) -> dict:
        """Quick summary: price, spread, volume, open interest."""
        m = self.get_market_details(ticker)
        yes_bid = _fp(m.get("yes_bid_dollars"))
        yes_ask = _fp(m.get("yes_ask_dollars"))
        return {
            "ticker": m.get("ticker"),
            "title": m.get("title"),
            "status": m.get("status"),
            "yes_bid": yes_bid,
            "yes_ask": yes_ask,
            "spread": round(yes_ask - yes_bid, 4) if yes_bid and yes_ask else None,
            "last_price": _fp(m.get("last_price_dollars")),
            "volume": _fp(m.get("volume_fp")),
            "open_interest": _fp(m.get("open_interest_fp")),
        }

    def batch_get_markets(self, tickers: List[str]) -> List[dict]:
        """Efficiently retrieve multiple markets in a single API call
        (the ``tickers`` query param supports comma-separated values)."""
        if not tickers:
            return []
        # API allows comma-separated tickers param
        resp = self.auth._request(
            "GET", "/markets", params={"tickers": ",".join(tickers)},
        )
        return resp.json().get("markets", [])

    # ------------------------------------------------------------------
    # Orderbook
    # ------------------------------------------------------------------

    def get_orderbook(self, ticker: str, depth: int = 0) -> dict:
        """Raw orderbook for a market.

        Parameters
        ----------
        depth : int
            Number of price levels per side (0 = all levels).

        Returns the ``orderbook_fp`` section with keys
        ``yes_dollars`` and ``no_dollars``.
        """
        params = {"depth": depth} if depth > 0 else {}
        resp = self.auth._request(
            "GET", f"/markets/{ticker}/orderbook", params=params,
        )
        data = resp.json()
        # Prefer the fixed-point version; fall back to legacy
        return data.get("orderbook_fp") or data.get("orderbook", {})

    def get_orderbook_df(self, ticker: str, depth: int = 0) -> pd.DataFrame:
        """Orderbook as a tidy DataFrame with columns:
        ``side, price, quantity``.

        YES bids are labelled ``"yes_bid"`` and NO bids ``"no_bid"``.
        A derived ``"yes_ask"`` row is added for each NO bid
        (price = 1.00 − no_bid_price) so you can see the full YES
        market in one view.
        """
        ob = self.get_orderbook(ticker, depth=depth)
        rows = []
        for price_str, qty_str in ob.get("yes_dollars", []):
            rows.append({"side": "yes_bid", "price": float(price_str),
                         "quantity": float(qty_str)})
        for price_str, qty_str in ob.get("no_dollars", []):
            no_price = float(price_str)
            qty = float(qty_str)
            rows.append({"side": "no_bid", "price": no_price,
                         "quantity": qty})
            # Mirror as a YES ask
            rows.append({"side": "yes_ask", "price": round(1.0 - no_price, 4),
                         "quantity": qty})

        df = pd.DataFrame(rows, columns=["side", "price", "quantity"])
        return df.sort_values("price").reset_index(drop=True)

    def format_orderbook(self, ticker: str, depth: int = 10) -> str:
        """Pretty-print the orderbook for terminal display."""
        df = self.get_orderbook_df(ticker, depth=depth)
        if df.empty:
            return f"  (empty orderbook for {ticker})"

        bids = df[df["side"] == "yes_bid"].sort_values("price", ascending=False)
        asks = df[df["side"] == "yes_ask"].sort_values("price", ascending=True)

        lines = [f"  Orderbook for {ticker}", ""]
        lines.append(f"  {'ASK':>8}  {'PRICE':>8}  {'BID':<8}")
        lines.append(f"  {'----':>8}  {'-----':>8}  {'---':<8}")

        for _, row in asks.head(depth).iloc[::-1].iterrows():
            lines.append(f"  {row['quantity']:>8.0f}  ${row['price']:<7.2f}")

        # Spread line
        best_bid = bids["price"].max() if not bids.empty else 0
        best_ask = asks["price"].min() if not asks.empty else 1
        spread = round(best_ask - best_bid, 4)
        lines.append(f"  {'':>8}  ---- spread ${spread:.2f} ----")

        for _, row in bids.head(depth).iterrows():
            lines.append(f"  {'':>8}  ${row['price']:<7.2f}  {row['quantity']:<8.0f}")

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Trades
    # ------------------------------------------------------------------

    def get_trades(self, ticker: str, limit: int = 100,
                   cursor: Optional[str] = None) -> dict:
        """Fetch recent public trades for a market."""
        params: dict = {"ticker": ticker, "limit": min(limit, 1000)}
        if cursor:
            params["cursor"] = cursor
        resp = self.auth._request("GET", "/markets/trades", params=params)
        return resp.json()

    # ------------------------------------------------------------------
    # DataFrame conversions
    # ------------------------------------------------------------------

    def markets_to_df(self, markets: List[dict]) -> pd.DataFrame:
        """Convert a list of Market dicts into an analysis-ready DataFrame.

        Selects the most useful columns and converts FixedPoint strings
        to numeric types.
        """
        if not markets:
            return pd.DataFrame()

        rows = []
        for m in markets:
            rows.append({
                "ticker": m.get("ticker"),
                "event_ticker": m.get("event_ticker"),
                "title": m.get("title"),
                "status": m.get("status"),
                "yes_bid": _fp(m.get("yes_bid_dollars")),
                "yes_ask": _fp(m.get("yes_ask_dollars")),
                "last_price": _fp(m.get("last_price_dollars")),
                "prev_price": _fp(m.get("previous_price_dollars")),
                "volume": _fp(m.get("volume_fp")),
                "volume_24h": _fp(m.get("volume_24h_fp")),
                "open_interest": _fp(m.get("open_interest_fp")),
                "liquidity": _fp(m.get("liquidity_dollars")),
                "close_time": m.get("close_time"),
            })

        df = pd.DataFrame(rows)
        # Derived columns
        if "yes_bid" in df.columns and "yes_ask" in df.columns:
            df["spread"] = (df["yes_ask"] - df["yes_bid"]).round(4)
            df["midpoint"] = ((df["yes_bid"] + df["yes_ask"]) / 2).round(4)
        return df

    def series_to_df(self, series_list: List[dict]) -> pd.DataFrame:
        """Convert a list of Series dicts into a DataFrame."""
        if not series_list:
            return pd.DataFrame()
        rows = []
        for s in series_list:
            rows.append({
                "ticker": s.get("ticker"),
                "title": s.get("title"),
                "category": s.get("category"),
                "frequency": s.get("frequency"),
                "tags": ", ".join(s.get("tags") or []),
            })
        return pd.DataFrame(rows)

    # ------------------------------------------------------------------
    # Summary / stats
    # ------------------------------------------------------------------

    def market_summary_stats(self, markets: Optional[List[dict]] = None) -> dict:
        """Compute summary statistics over a list of markets.

        If *markets* is None, fetches all open markets.
        """
        if markets is None:
            markets = self.get_all_markets(status="open")

        df = self.markets_to_df(markets)
        if df.empty:
            return {"total_markets": 0}

        return {
            "total_markets": len(df),
            "unique_events": df["event_ticker"].nunique(),
            "statuses": df["status"].value_counts().to_dict(),
            "price_range": {
                "min": df["last_price"].min(),
                "max": df["last_price"].max(),
                "mean": round(df["last_price"].mean(), 4),
                "median": round(df["last_price"].median(), 4),
            },
            "volume_total": df["volume"].sum(),
            "avg_spread": round(df["spread"].mean(), 4) if "spread" in df else None,
        }

    # ------------------------------------------------------------------
    # Repr
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return f"<MarketDataClient via {self.auth!r}>"


# ---------------------------------------------------------------------------
# Quick smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    )

    print("=" * 60)
    print("Market Data Client — Quick Smoke Test")
    print("=" * 60)

    client = MarketDataClient()
    print(f"\n{client}")

    # Categories
    cats = client.get_series_categories()
    print(f"\nSeries categories ({len(cats)}): {cats}")

    # Fetch a page of open markets
    page = client.get_markets(limit=5, status="open")
    markets = page.get("markets", [])
    print(f"\nSample markets ({len(markets)}):")
    for m in markets[:5]:
        print(f"  {m['ticker']:30s}  last=${_fp(m.get('last_price_dollars')) or 0:.2f}"
              f"  vol={_fp(m.get('volume_fp')) or 0:.0f}")

    # Orderbook for the first market
    if markets:
        ticker = markets[0]["ticker"]
        print(f"\n{client.format_orderbook(ticker)}")

    print("\n✓ Smoke test complete")
