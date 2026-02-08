"""
Sustained Connection Test — Experiment 1.1
==========================================
Validates that KalshiAuthClient can maintain a stable, authenticated
connection over extended periods, automatically refreshing as needed.

Three test modes
----------------
    basic     Single authentication + a few API calls (~10 seconds).
    quick     5-minute stability test with checks every 30 seconds.
    extended  2-hour endurance test that exercises the automatic
              session-refresh logic (tokens conceptually expire at 30 min,
              refresh fires at 25 min).

Usage
-----
    python test_sustained_connection.py              # defaults to "basic"
    python test_sustained_connection.py basic
    python test_sustained_connection.py quick
    python test_sustained_connection.py extended
"""

import argparse
import datetime
import logging
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pandas as pd

from src.kalshi_auth_client import KalshiAuthClient

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# ANSI color helpers (works on macOS / Linux terminals)
# ---------------------------------------------------------------------------

GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _ok(msg: str) -> str:
    return f"{GREEN}[PASS]{RESET} {msg}"


def _warn(msg: str) -> str:
    return f"{YELLOW}[WARN]{RESET} {msg}"


def _fail(msg: str) -> str:
    return f"{RED}[FAIL]{RESET} {msg}"


def _info(msg: str) -> str:
    return f"{CYAN}[INFO]{RESET} {msg}"


def _header(title: str):
    width = 60
    print(f"\n{BOLD}{'=' * width}")
    print(f"  {title}")
    print(f"{'=' * width}{RESET}\n")


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

def check_exchange_status(client: KalshiAuthClient) -> bool:
    """Return True if the exchange status endpoint responds."""
    try:
        status = client.get_exchange_status()
        active = status.get("exchange_active", False)
        trading = status.get("trading_active", False)
        print(_ok(f"Exchange active={active}, trading={trading}"))
        return True
    except Exception as exc:
        print(_fail(f"Exchange status failed: {exc}"))
        return False


def check_balance(client: KalshiAuthClient) -> bool:
    """Return True if the balance endpoint responds."""
    try:
        balance = client.get_balance()
        cents = balance.get("balance", 0)
        print(_ok(f"Balance: ${cents / 100:,.2f}"))
        return True
    except Exception as exc:
        print(_fail(f"Balance check failed: {exc}"))
        return False


def check_health(client: KalshiAuthClient) -> dict:
    """Run the client health check and pretty-print results."""
    report = client.health_check()
    status = report["status"]
    color = GREEN if status == "healthy" else (YELLOW if status == "degraded" else RED)
    print(f"  Health: {color}{status}{RESET}  |  "
          f"session_age={report['session_age_sec']:.0f}s  |  "
          f"needs_refresh={report['needs_refresh']}  |  "
          f"expired={report['is_expired']}")
    return report


# ---------------------------------------------------------------------------
# Test modes
# ---------------------------------------------------------------------------

def test_basic(client: KalshiAuthClient) -> bool:
    """Single round of authentication + API calls."""
    _header("Basic Connectivity Test")
    passed = True

    print(_info(f"Environment: {client.environment}"))
    print(_info(f"Base URL:    {client.base_url}"))
    print()

    # 1. Exchange status
    if not check_exchange_status(client):
        passed = False

    # 2. Balance
    if not check_balance(client):
        passed = False

    # 3. Health check
    report = check_health(client)
    if report["status"] == "disconnected":
        passed = False

    # 4. Session info
    info = client.session_info()
    print()
    print(_info("Session info:"))
    for k, v in info.items():
        print(f"    {k}: {v}")

    print()
    if passed:
        print(_ok("Basic test PASSED"))
    else:
        print(_fail("Basic test FAILED"))
    return passed


def test_quick(client: KalshiAuthClient) -> bool:
    """5-minute stability test — checks every 30 seconds."""
    _header("Quick Stability Test (5 minutes)")
    duration_sec = 5 * 60
    interval_sec = 30
    return _run_sustained_test(client, duration_sec, interval_sec)


def test_extended(client: KalshiAuthClient) -> bool:
    """2-hour endurance test — checks every 60 seconds.

    This test is long enough to exercise at least 3 full refresh cycles
    (refresh fires at 25 min, session lifetime is 30 min).
    """
    _header("Extended Endurance Test (2 hours)")
    duration_sec = 2 * 60 * 60
    interval_sec = 60
    return _run_sustained_test(client, duration_sec, interval_sec)


def _run_sustained_test(
    client: KalshiAuthClient,
    duration_sec: int,
    interval_sec: int,
) -> bool:
    """Core loop shared by the quick and extended tests.

    Periodically calls health_check(), records results in a list, and
    summarises them at the end with pandas.
    """
    records = []
    start = time.time()
    end_time = start + duration_sec
    check_num = 0
    failures = 0

    total_checks = duration_sec // interval_sec
    print(_info(f"Duration:  {duration_sec // 60} min"))
    print(_info(f"Interval:  {interval_sec}s"))
    print(_info(f"Expected checks: ~{total_checks}"))
    print()

    try:
        while time.time() < end_time:
            check_num += 1
            elapsed = time.time() - start
            remaining = end_time - time.time()

            print(f"\n--- Check #{check_num}  "
                  f"(elapsed {elapsed / 60:.1f} min, "
                  f"remaining {remaining / 60:.1f} min) ---")

            report = check_health(client)
            record = {
                "check": check_num,
                "timestamp": datetime.datetime.now().isoformat(),
                "elapsed_sec": round(elapsed, 1),
                "status": report["status"],
                "session_age_sec": report["session_age_sec"],
                "needs_refresh": report["needs_refresh"],
                "is_expired": report["is_expired"],
                "balance_cents": report["balance_cents"],
            }
            records.append(record)

            if report["status"] != "healthy":
                failures += 1
                print(_warn(f"Unhealthy status at check #{check_num}"))

            # Sleep until the next check (or break if we'd overshoot)
            if time.time() + interval_sec > end_time:
                break
            time.sleep(interval_sec)

    except KeyboardInterrupt:
        print(f"\n{YELLOW}Test interrupted by user after {check_num} checks.{RESET}")

    # ---- Summary ----
    _header("Test Summary")

    if not records:
        print(_fail("No checks completed"))
        return False

    df = pd.DataFrame(records)
    total = len(df)
    healthy = (df["status"] == "healthy").sum()
    pct = healthy / total * 100

    print(f"  Total checks:    {total}")
    print(f"  Healthy:         {healthy}  ({pct:.1f}%)")
    print(f"  Failures:        {failures}")
    print(f"  Duration:        {df['elapsed_sec'].max() / 60:.1f} min")
    print(f"  Max session age: {df['session_age_sec'].max():.0f}s")
    print()

    # Show a few rows
    print(_info("Sample results (first & last 3 rows):"))
    display_cols = ["check", "elapsed_sec", "status", "session_age_sec", "needs_refresh"]
    print(df[display_cols].head(3).to_string(index=False))
    if len(df) > 6:
        print("  ...")
    print(df[display_cols].tail(3).to_string(index=False))
    print()

    passed = pct >= 95.0  # allow a small number of transient failures
    if passed:
        print(_ok(f"Sustained test PASSED ({pct:.1f}% healthy)"))
    else:
        print(_fail(f"Sustained test FAILED ({pct:.1f}% healthy — need ≥ 95%)"))
    return passed


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Test sustained connection to the Kalshi API",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default="basic",
        choices=["basic", "quick", "extended"],
        help="Test mode: basic (default), quick (5 min), or extended (2 hr)",
    )
    args = parser.parse_args()

    _header("Kalshi Sustained Connection Test")
    print(_info(f"Mode: {args.mode}"))
    print(_info(f"Time: {datetime.datetime.now().isoformat()}"))
    print()

    # Authenticate
    try:
        print(_info("Creating client and authenticating…"))
        client = KalshiAuthClient()
        print(_ok(f"Authenticated ({client.environment})"))
    except Exception as exc:
        print(_fail(f"Could not authenticate: {exc}"))
        sys.exit(1)

    # Run the selected test
    test_fn = {
        "basic": test_basic,
        "quick": test_quick,
        "extended": test_extended,
    }[args.mode]

    passed = test_fn(client)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
