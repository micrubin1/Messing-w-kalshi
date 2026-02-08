"""
Market Discovery Test — Experiment 1.2
=======================================
Validates that MarketDataClient can discover markets, retrieve data,
access orderbooks, and search/filter across categories.

Usage
-----
    python test_market_discovery.py
"""

import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.market_data_client import MarketDataClient, _fp

# ---------------------------------------------------------------------------
# ANSI helpers
# ---------------------------------------------------------------------------

GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _ok(msg):   print(f"{GREEN}[PASS]{RESET} {msg}")
def _warn(msg): print(f"{YELLOW}[WARN]{RESET} {msg}")
def _fail(msg): print(f"{RED}[FAIL]{RESET} {msg}")
def _info(msg): print(f"{CYAN}[INFO]{RESET} {msg}")

def _header(title):
    print(f"\n{BOLD}{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}{RESET}\n")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_series_categories(client: MarketDataClient) -> bool:
    """Verify we can retrieve series and their categories."""
    _header("Test 1: Series & Categories")
    try:
        categories = client.get_series_categories()
        if not categories:
            _warn("No categories returned (API may be empty)")
            return True  # not a failure, just no data

        _ok(f"Found {len(categories)} categories:")
        for cat in categories:
            print(f"    - {cat}")

        # Get a few series to show detail
        all_series = client.get_series()
        df = client.series_to_df(all_series)
        print(f"\n  Total series: {len(df)}")
        if not df.empty:
            print(f"\n  Sample series (first 5):")
            print(df[["ticker", "title", "category"]].head().to_string(index=False))
        return True
    except Exception as exc:
        _fail(f"Series retrieval failed: {exc}")
        return False


def test_market_discovery(client: MarketDataClient) -> bool:
    """Verify we can list open markets and convert to DataFrame."""
    _header("Test 2: Market Discovery")
    try:
        markets = client.get_all_markets(status="open")
        _ok(f"Retrieved {len(markets)} open markets")

        if len(markets) < 10:
            _warn("Fewer than 10 open markets found")

        df = client.markets_to_df(markets)
        print(f"\n  DataFrame shape: {df.shape}")
        print(f"  Unique events:   {df['event_ticker'].nunique()}")

        # Show a sample
        cols = ["ticker", "last_price", "volume", "spread"]
        available_cols = [c for c in cols if c in df.columns]
        print(f"\n  Sample markets (top 5 by volume):")
        top = df.nlargest(5, "volume", keep="first") if "volume" in df else df.head()
        print(top[available_cols].to_string(index=False))
        return True
    except Exception as exc:
        _fail(f"Market discovery failed: {exc}")
        return False


def test_market_details(client: MarketDataClient) -> bool:
    """Retrieve detailed info for specific markets."""
    _header("Test 3: Market Detail & Snapshots")
    try:
        # Grab a few tickers from open markets
        page = client.get_markets(limit=5, status="open")
        markets = page.get("markets", [])
        if not markets:
            _warn("No open markets to inspect")
            return True

        for m in markets[:3]:
            ticker = m["ticker"]
            snap = client.get_market_snapshot(ticker)
            print(f"  {ticker}")
            print(f"    Title:      {snap.get('title', 'N/A')[:60]}")
            print(f"    Last price: ${snap['last_price'] or 0:.2f}")
            print(f"    Bid/Ask:    ${snap['yes_bid'] or 0:.2f} / ${snap['yes_ask'] or 0:.2f}")
            print(f"    Spread:     ${snap['spread'] or 0:.4f}")
            print(f"    Volume:     {snap['volume'] or 0:.0f}")
            print()

        _ok(f"Retrieved details for {min(3, len(markets))} markets")
        return True
    except Exception as exc:
        _fail(f"Market detail retrieval failed: {exc}")
        return False


def test_batch_get(client: MarketDataClient) -> bool:
    """Verify batch retrieval of multiple markets in one call."""
    _header("Test 4: Batch Market Retrieval")
    try:
        page = client.get_markets(limit=5, status="open")
        tickers = [m["ticker"] for m in page.get("markets", [])]
        if len(tickers) < 2:
            _warn("Not enough markets to test batch retrieval")
            return True

        results = client.batch_get_markets(tickers)
        _ok(f"Batch-requested {len(tickers)} tickers, got {len(results)} back")
        return True
    except Exception as exc:
        _fail(f"Batch retrieval failed: {exc}")
        return False


def test_orderbook(client: MarketDataClient) -> bool:
    """Retrieve and display an orderbook."""
    _header("Test 5: Orderbook Retrieval")
    try:
        # Find a market with some liquidity
        markets = client.get_all_markets(status="open")
        df = client.markets_to_df(markets)
        # Pick the market with highest volume
        if df.empty:
            _warn("No open markets for orderbook test")
            return True

        best = df.nlargest(1, "volume").iloc[0]
        ticker = best["ticker"]
        _info(f"Orderbook for highest-volume market: {ticker}")

        # Raw data
        ob_df = client.get_orderbook_df(ticker, depth=10)
        print(f"\n  Orderbook levels: {len(ob_df)}")
        if not ob_df.empty:
            print(f"  Sides: {ob_df['side'].value_counts().to_dict()}")

        # Pretty-printed
        print()
        print(client.format_orderbook(ticker, depth=5))

        _ok("Orderbook retrieved and formatted")
        return True
    except Exception as exc:
        _fail(f"Orderbook retrieval failed: {exc}")
        return False


def test_search(client: MarketDataClient) -> bool:
    """Test client-side keyword search."""
    _header("Test 6: Market Search")
    try:
        # Try a few common keywords
        keywords = ["president", "GDP", "weather", "bitcoin", "fed"]
        any_found = False

        for kw in keywords:
            results = client.search_markets(kw)
            count = len(results)
            if count > 0:
                any_found = True
                print(f"  '{kw}': {count} market(s)")
                # Show first result
                first = results[0]
                print(f"    e.g. {first['ticker']} — {(first.get('title') or '')[:55]}")
            else:
                print(f"  '{kw}': 0 markets")

        if any_found:
            _ok("Search returned results for at least one keyword")
        else:
            _warn("No results for any keyword — market titles may use different terms")
        return True
    except Exception as exc:
        _fail(f"Search failed: {exc}")
        return False


def test_events(client: MarketDataClient) -> bool:
    """Verify event listing and drill-down."""
    _header("Test 7: Events")
    try:
        resp = client.get_events(limit=5, status="open")
        events = resp.get("events", [])
        _ok(f"Retrieved {len(events)} open events")

        for ev in events[:3]:
            ticker = ev.get("event_ticker", "?")
            title = ev.get("title", "N/A")[:55]
            category = ev.get("category", "?")
            print(f"  {ticker:30s}  [{category}]  {title}")

        # Drill into one event to see its markets
        if events:
            ev_ticker = events[0]["event_ticker"]
            detail = client.get_event_detail(ev_ticker, with_nested_markets=True)
            nested = detail.get("event", {}).get("markets", [])
            top_level = detail.get("markets", [])
            market_count = len(nested) if nested else len(top_level)
            print(f"\n  Event '{ev_ticker}' has {market_count} market(s)")

        return True
    except Exception as exc:
        _fail(f"Event retrieval failed: {exc}")
        return False


def test_summary_stats(client: MarketDataClient) -> bool:
    """Compute and display summary statistics."""
    _header("Test 8: Summary Statistics")
    try:
        stats = client.market_summary_stats()
        _ok(f"Computed stats over {stats['total_markets']} markets")
        for k, v in stats.items():
            print(f"    {k}: {v}")
        return True
    except Exception as exc:
        _fail(f"Summary stats failed: {exc}")
        return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s  %(levelname)s  %(message)s",
    )

    _header("Experiment 1.2 — Market Discovery Test Suite")

    try:
        _info("Connecting to Kalshi…")
        client = MarketDataClient()
        _ok(f"Connected ({client.auth.environment})")
    except Exception as exc:
        _fail(f"Could not connect: {exc}")
        sys.exit(1)

    tests = [
        test_series_categories,
        test_market_discovery,
        test_market_details,
        test_batch_get,
        test_orderbook,
        test_search,
        test_events,
        test_summary_stats,
    ]

    passed = 0
    failed = 0
    for test_fn in tests:
        try:
            if test_fn(client):
                passed += 1
            else:
                failed += 1
        except Exception as exc:
            _fail(f"Unexpected error in {test_fn.__name__}: {exc}")
            failed += 1

    _header("Results")
    print(f"  Passed: {passed}/{passed + failed}")
    print(f"  Failed: {failed}/{passed + failed}")
    if failed == 0:
        _ok("All tests passed!")
    else:
        _fail(f"{failed} test(s) failed")
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
