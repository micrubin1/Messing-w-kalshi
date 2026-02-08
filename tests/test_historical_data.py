"""
Historical Data Test — Experiment 1.3
======================================
Validates candlestick retrieval, trade history, analysis methods,
and CSV export/import.

Usage
-----
    python test_historical_data.py
"""

import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.market_data_client import MarketDataClient
from src.historical_data_client import HistoricalDataClient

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


def _find_liquid_tickers(mdc: MarketDataClient, n: int = 5):
    """Return the top *n* market tickers by volume."""
    all_mkts = mdc.get_all_markets(status="open")
    df = mdc.markets_to_df(all_mkts)
    top = df.dropna(subset=["volume"]).nlargest(n, "volume")
    return top["ticker"].tolist(), top


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_candlestick_retrieval(hdc, tickers):
    """Retrieve hourly candlesticks for multiple markets."""
    _header("Test 1: Candlestick Retrieval (Hourly, 7 days)")
    try:
        for ticker in tickers[:3]:
            df = hdc.get_price_history(ticker, days=7, interval="1h")
            non_null = df["close"].notna().sum() if not df.empty else 0
            print(f"  {ticker[:50]:50s}  rows={len(df):>4d}  "
                  f"with_trades={non_null:>3d}")

        _ok(f"Retrieved hourly candles for {min(3, len(tickers))} markets")
        return True
    except Exception as exc:
        _fail(f"Candlestick retrieval failed: {exc}")
        return False


def test_daily_candlesticks(hdc, tickers):
    """Retrieve daily candlesticks for 30 days."""
    _header("Test 2: Daily Candlesticks (30 days)")
    try:
        ticker = tickers[0]
        df = hdc.get_price_history(ticker, days=30, interval="1d")
        print(f"  Ticker: {ticker}")
        print(f"  Rows:   {len(df)}")
        if not df.empty:
            print(f"  Range:  {df['timestamp'].min()} → {df['timestamp'].max()}")
            cols = ["timestamp", "open", "high", "low", "close", "volume"]
            available = [c for c in cols if c in df.columns]
            print(f"\n  Last 5 candles:")
            print(df[available].tail().to_string(index=False))
        _ok("Daily candlestick retrieval successful")
        return True
    except Exception as exc:
        _fail(f"Daily candlestick retrieval failed: {exc}")
        return False


def test_batch_candlesticks(hdc, tickers):
    """Batch-retrieve candlesticks for multiple markets."""
    _header("Test 3: Batch Candlestick Retrieval")
    try:
        batch = tickers[:5]
        results = hdc.get_multiple_candlesticks(batch, days=7, interval="1d")
        print(f"  Requested: {len(batch)} tickers")
        print(f"  Returned:  {len(results)} tickers")
        for t, df in results.items():
            print(f"    {t[:50]:50s}  {len(df)} candles")
        _ok("Batch retrieval successful")
        return True
    except Exception as exc:
        _fail(f"Batch candlestick retrieval failed: {exc}")
        return False


def test_trade_history(hdc, tickers):
    """Retrieve recent trades for a market."""
    _header("Test 4: Trade History")
    try:
        ticker = tickers[0]
        df = hdc.get_trades(ticker, limit=100, max_pages=1)
        print(f"  Ticker: {ticker}")
        print(f"  Trades: {len(df)}")
        if not df.empty:
            print(f"  Range:  {df['timestamp'].min()} → {df['timestamp'].max()}")
            print(f"\n  Recent trades:")
            print(df[["timestamp", "yes_price", "quantity", "taker_side"]].head(5).to_string(index=False))
        _ok("Trade history retrieval successful")
        return True
    except Exception as exc:
        _fail(f"Trade history failed: {exc}")
        return False


def test_price_changes(hdc, tickers):
    """Calculate price changes and cumulative returns."""
    _header("Test 5: Price Change Analysis")
    try:
        ticker = tickers[0]
        df = hdc.calculate_price_changes(ticker, days=30, interval="1d")
        if df.empty or "change" not in df.columns:
            _warn(f"No trade data for {ticker} — skipping")
            return True

        print(f"  Ticker: {ticker}")
        print(f"  Data points: {len(df)}")
        cols = ["timestamp", "close", "change", "change_pct", "cum_return"]
        available = [c for c in cols if c in df.columns]
        print(df[available].tail(5).to_string(index=False))
        _ok("Price change analysis successful")
        return True
    except Exception as exc:
        _fail(f"Price change analysis failed: {exc}")
        return False


def test_volatility(hdc, tickers):
    """Calculate volatility metrics for multiple markets."""
    _header("Test 6: Volatility Analysis")
    try:
        for ticker in tickers[:3]:
            vol = hdc.calculate_volatility(ticker, days=30, interval="1d")
            dp = vol.get("data_points", 0)
            if dp > 0:
                print(f"  {ticker[:45]:45s}  std={vol['std_dev']:.4f}  "
                      f"range={vol['price_range']:.4f}  "
                      f"max_dd={vol['max_drawdown']:.4f}  "
                      f"vol={vol['total_volume']:.0f}")
            else:
                print(f"  {ticker[:45]:45s}  (no data)")
        _ok("Volatility analysis successful")
        return True
    except Exception as exc:
        _fail(f"Volatility analysis failed: {exc}")
        return False


def test_trend_identification(hdc, tickers):
    """Identify price trends."""
    _header("Test 7: Trend Identification")
    try:
        for ticker in tickers[:3]:
            trend = hdc.identify_price_trends(ticker, days=30, interval="1d")
            t = trend.get("trend", "?")
            nc = trend.get("net_change", 0)
            up_pct = trend.get("up_pct", 0)
            print(f"  {ticker[:45]:45s}  trend={t:10s}  "
                  f"net_chg={nc:+.4f}  up%={up_pct:.0f}%")
        _ok("Trend identification successful")
        return True
    except Exception as exc:
        _fail(f"Trend identification failed: {exc}")
        return False


def test_liquidity_analysis(hdc, tickers):
    """Assess market liquidity."""
    _header("Test 8: Liquidity Analysis")
    try:
        for ticker in tickers[:3]:
            liq = hdc.analyze_liquidity(ticker, days=30)
            a = liq.get("assessment", "?")
            avg = liq.get("avg_daily_volume", 0)
            act = liq.get("activity_pct", 0)
            print(f"  {ticker[:45]:45s}  {a:8s}  "
                  f"avg_daily={avg:>10.1f}  active={act:.0f}%")
        _ok("Liquidity analysis successful")
        return True
    except Exception as exc:
        _fail(f"Liquidity analysis failed: {exc}")
        return False


def test_csv_export(hdc, tickers):
    """Export candlestick data to CSV and reload it."""
    _header("Test 9: CSV Export / Import")
    try:
        ticker = tickers[0]
        df = hdc.get_price_history(ticker, days=7, interval="1h")
        if df.empty:
            _warn("No data to export")
            return True

        filename = "test_export.csv"
        path = hdc.export_to_csv(df, filename)
        print(f"  Exported {len(df)} rows → {path}")

        loaded = hdc.load_from_csv(filename)
        print(f"  Loaded  {len(loaded)} rows ← {path}")

        # Clean up
        os.remove(path)
        try:
            os.rmdir(hdc.cache_dir)
        except OSError:
            pass

        _ok("CSV round-trip successful")
        return True
    except Exception as exc:
        _fail(f"CSV export/import failed: {exc}")
        return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s  %(levelname)s  %(message)s",
    )

    _header("Experiment 1.3 — Historical Data Test Suite")

    try:
        _info("Connecting and finding liquid markets…")
        mdc = MarketDataClient()
        tickers, top_df = _find_liquid_tickers(mdc, n=5)
        hdc = HistoricalDataClient(auth_client=mdc.auth)
        _ok(f"Connected ({mdc.auth.environment})")
        print(f"\n  Top {len(tickers)} markets by volume:")
        for _, row in top_df.iterrows():
            print(f"    {row['ticker'][:50]:50s}  vol={row['volume']:>12.0f}")
        print()
    except Exception as exc:
        _fail(f"Setup failed: {exc}")
        sys.exit(1)

    tests = [
        test_candlestick_retrieval,
        test_daily_candlesticks,
        test_batch_candlesticks,
        test_trade_history,
        test_price_changes,
        test_volatility,
        test_trend_identification,
        test_liquidity_analysis,
        test_csv_export,
    ]

    passed = 0
    failed = 0
    for test_fn in tests:
        try:
            if test_fn(hdc, tickers):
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
