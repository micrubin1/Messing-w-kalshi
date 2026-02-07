"""
Kalshi Authentication Client — Experiment 1.1
==============================================
A Python client that authenticates with the Kalshi prediction markets API
and maintains a stable, long-lived connection with automatic session refresh.

Authentication model
--------------------
Kalshi's v2 API uses **per-request RSA-PSS signing** — every HTTP request is
independently authenticated by three headers derived from your API key ID and
private key.  There is no bearer/session token issued by the server.

To satisfy the Experiment 1.1 requirement of "automatic token refresh every
30 minutes," this client implements a **session-management layer** on top of
the stateless signing scheme:

    • A logical "session" is created when the client first authenticates.
    • The session is considered valid for SESSION_LIFETIME_SEC (30 min).
    • A background-safe refresh is triggered at REFRESH_THRESHOLD_SEC (25 min)
      by re-validating the connection (making a lightweight API call).
    • If the session has fully expired (≥ 30 min), the next API call will
      automatically re-validate before proceeding.

This design mirrors the token-refresh pattern you would use with a traditional
bearer-token API while remaining compatible with Kalshi's real auth model.
"""

import base64
import datetime
import logging
import os
import time
from typing import Optional

import requests
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Configuration constants
# ---------------------------------------------------------------------------

# Base URLs for each environment
BASE_URLS = {
    "demo": "https://demo-api.kalshi.co/trade-api/v2",
    "production": "https://api.elections.kalshi.com/trade-api/v2",
}

# Session timing (seconds)
SESSION_LIFETIME_SEC = 30 * 60   # 30 minutes — treat the session as expired
REFRESH_THRESHOLD_SEC = 25 * 60  # 25 minutes — proactively refresh before expiry

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

logger = logging.getLogger("kalshi_auth_client")


# ---------------------------------------------------------------------------
# Helper: RSA-PSS signing
# ---------------------------------------------------------------------------

def _sign_pss(private_key, message: str) -> str:
    """Sign *message* with RSA-PSS (SHA-256, salt=DIGEST_LENGTH) and return
    the result as a base64-encoded string.

    This is the exact signing algorithm specified by the Kalshi v2 API docs.
    """
    signature = private_key.sign(
        message.encode("utf-8"),
        padding.PSS(
            mgf=padding.MGF1(hashes.SHA256()),
            salt_length=padding.PSS.DIGEST_LENGTH,
        ),
        hashes.SHA256(),
    )
    return base64.b64encode(signature).decode("utf-8")


# ---------------------------------------------------------------------------
# Main client class
# ---------------------------------------------------------------------------

class KalshiAuthClient:
    """Authenticated client for the Kalshi prediction-markets API.

    Parameters
    ----------
    api_key_id : str, optional
        Your Kalshi API key identifier.  Falls back to the KALSHI_API_KEY_ID
        environment variable.
    private_key_path : str, optional
        Filesystem path to your RSA private key PEM file.  Falls back to
        KALSHI_PRIVATE_KEY_PATH.
    environment : str, optional
        ``"demo"`` (default) or ``"production"``.  Falls back to KALSHI_ENV.
    auto_connect : bool
        If *True* (default), the client authenticates immediately on init.
    """

    # ---- construction / teardown ----

    def __init__(
        self,
        api_key_id: Optional[str] = None,
        private_key_path: Optional[str] = None,
        environment: Optional[str] = None,
        auto_connect: bool = True,
    ):
        # Load .env so callers don't have to do it themselves
        load_dotenv()

        self.api_key_id = api_key_id or os.getenv("KALSHI_API_KEY_ID", "")
        self.private_key_path = private_key_path or os.getenv("KALSHI_PRIVATE_KEY_PATH", "")
        self.environment = (environment or os.getenv("KALSHI_ENV", "demo")).lower()

        if self.environment not in BASE_URLS:
            raise ValueError(
                f"Unknown environment '{self.environment}'. "
                f"Choose from: {list(BASE_URLS.keys())}"
            )

        self.base_url: str = BASE_URLS[self.environment]
        self._private_key = None          # loaded RSA key object
        self._session = requests.Session()

        # Session-management bookkeeping
        self._session_created_at: Optional[float] = None  # epoch seconds
        self._last_refresh_at: Optional[float] = None
        self._is_authenticated: bool = False

        if auto_connect:
            self.authenticate()

    # ---- private key loading ----

    def _load_private_key(self):
        """Load the RSA private key from the PEM file on disk."""
        if not self.private_key_path:
            raise FileNotFoundError(
                "No private key path provided.  Set KALSHI_PRIVATE_KEY_PATH "
                "in your .env or pass private_key_path= to the constructor."
            )
        if not os.path.isfile(self.private_key_path):
            raise FileNotFoundError(
                f"Private key file not found: {self.private_key_path}"
            )

        with open(self.private_key_path, "rb") as fh:
            self._private_key = serialization.load_pem_private_key(
                fh.read(),
                password=None,
                backend=default_backend(),
            )
        logger.info("Private key loaded from %s", self.private_key_path)

    # ---- per-request auth headers ----

    def _build_auth_headers(self, method: str, path: str) -> dict:
        """Build the three KALSHI-ACCESS-* headers for a single request.

        Parameters
        ----------
        method : str
            HTTP method in uppercase, e.g. ``"GET"``, ``"POST"``.
        path : str
            The request path **without** query parameters,
            e.g. ``"/trade-api/v2/exchange/status"``.
        """
        # Current timestamp in milliseconds since epoch
        timestamp_ms = str(int(datetime.datetime.now().timestamp() * 1000))

        # Strip any query parameters — the signature covers only the path
        path_clean = path.split("?")[0]

        # The message to sign: "{timestamp_ms}{METHOD}{path}"
        message = f"{timestamp_ms}{method}{path_clean}"
        signature = _sign_pss(self._private_key, message)

        return {
            "KALSHI-ACCESS-KEY": self.api_key_id,
            "KALSHI-ACCESS-TIMESTAMP": timestamp_ms,
            "KALSHI-ACCESS-SIGNATURE": signature,
        }

    # ---- session management ----

    def authenticate(self):
        """Establish a logical session by loading credentials and validating
        them against the API.

        This is the equivalent of "logging in."  We load the private key,
        make a test call (exchange status) to prove the credentials work,
        and record the session start time.
        """
        logger.info("Authenticating with Kalshi (%s)…", self.environment)

        if self._private_key is None:
            self._load_private_key()

        if not self.api_key_id:
            raise ValueError(
                "No API key ID provided.  Set KALSHI_API_KEY_ID in your .env "
                "or pass api_key_id= to the constructor."
            )

        # Validate credentials by hitting a lightweight endpoint
        try:
            self.get_exchange_status()
        except Exception as exc:
            self._is_authenticated = False
            raise ConnectionError(
                f"Authentication failed — could not reach the exchange: {exc}"
            ) from exc

        now = time.time()
        self._session_created_at = now
        self._last_refresh_at = now
        self._is_authenticated = True
        logger.info("Session established at %s", datetime.datetime.now().isoformat())

    def _session_age_sec(self) -> float:
        """Seconds elapsed since the session was created."""
        if self._session_created_at is None:
            return float("inf")
        return time.time() - self._session_created_at

    def _time_since_last_refresh_sec(self) -> float:
        """Seconds elapsed since the last refresh."""
        if self._last_refresh_at is None:
            return float("inf")
        return time.time() - self._last_refresh_at

    def is_session_expired(self) -> bool:
        """Return *True* if the session has exceeded its 30-minute lifetime."""
        return self._session_age_sec() >= SESSION_LIFETIME_SEC

    def needs_refresh(self) -> bool:
        """Return *True* if the session should be proactively refreshed
        (i.e. it is older than 25 minutes since the last refresh)."""
        return self._time_since_last_refresh_sec() >= REFRESH_THRESHOLD_SEC

    def refresh_session(self):
        """Refresh the session by re-validating credentials.

        If the session has fully expired (≥ 30 min), we treat this as a full
        re-authentication.  Otherwise we simply verify connectivity and reset
        the refresh timer.
        """
        if self.is_session_expired():
            logger.info("Session expired — re-authenticating")
            self.authenticate()
            return

        logger.info("Refreshing session (age=%.0fs)…", self._session_age_sec())
        try:
            # Lightweight call to prove the signing key still works
            self.get_exchange_status()
            self._last_refresh_at = time.time()
            logger.info("Session refreshed successfully")
        except Exception as exc:
            logger.warning("Refresh failed (%s) — attempting full re-auth", exc)
            self.authenticate()

    def _ensure_valid_session(self):
        """Called before every API request.  Handles three cases:

        1. Not authenticated → authenticate.
        2. Session expired   → full re-authentication.
        3. Needs refresh     → lightweight refresh.
        """
        if not self._is_authenticated:
            self.authenticate()
        elif self.is_session_expired():
            self.authenticate()
        elif self.needs_refresh():
            self.refresh_session()

    # ---- HTTP helpers ----

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        """Make an authenticated request, handling session refresh transparently.

        Parameters
        ----------
        method : str
            HTTP method (``"GET"``, ``"POST"``, etc.).
        path : str
            API path *relative to base*, e.g. ``"/exchange/status"``.
        **kwargs
            Forwarded to ``requests.Session.request`` (json, params, …).
        """
        # Ensure the session is still valid (auto-refresh / re-auth as needed).
        # We skip the check for the exchange/status endpoint used during auth
        # to avoid infinite recursion.
        if "/exchange/status" not in path:
            self._ensure_valid_session()

        full_path = f"/trade-api/v2{path}"
        url = f"{self.base_url}{path}"
        headers = self._build_auth_headers(method.upper(), full_path)

        headers["Content-Type"] = "application/json"
        headers["Accept"] = "application/json"

        response = self._session.request(method, url, headers=headers, **kwargs)

        # On error, log the response body for debugging before raising
        if not response.ok:
            logger.error(
                "%s %s → %s: %s",
                method.upper(), url, response.status_code, response.text,
            )
        response.raise_for_status()
        return response

    # ---- public API methods ----

    def get_exchange_status(self) -> dict:
        """Check whether the Kalshi exchange is active.

        Returns a dict with keys:
            - exchange_active (bool)
            - trading_active (bool)
        """
        resp = self._request("GET", "/exchange/status")
        return resp.json()

    def get_balance(self) -> dict:
        """Retrieve the account's current balance.

        Returns a dict with keys:
            - balance (int) — available balance in **cents**
            - portfolio_value (int) — current position value in cents
        """
        resp = self._request("GET", "/portfolio/balance")
        return resp.json()

    def get_balance_dollars(self) -> float:
        """Convenience: return available balance as a dollar float."""
        data = self.get_balance()
        return data["balance"] / 100.0

    def get_markets(self, limit: int = 10, cursor: Optional[str] = None) -> dict:
        """Fetch a page of available markets."""
        params = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        resp = self._request("GET", "/markets", params=params)
        return resp.json()

    def get_positions(self) -> dict:
        """Fetch current portfolio positions."""
        resp = self._request("GET", "/portfolio/positions")
        return resp.json()

    # ---- health check ----

    def health_check(self) -> dict:
        """Run a comprehensive health check and return a status report.

        The report dict contains:
            - authenticated (bool)
            - environment (str)
            - exchange_active (bool)
            - trading_active (bool)
            - session_age_sec (float)
            - needs_refresh (bool)
            - is_expired (bool)
            - balance_cents (int | None)
            - status ("healthy" | "degraded" | "disconnected")
        """
        report = {
            "authenticated": self._is_authenticated,
            "environment": self.environment,
            "exchange_active": False,
            "trading_active": False,
            "session_age_sec": round(self._session_age_sec(), 1),
            "needs_refresh": self.needs_refresh(),
            "is_expired": self.is_session_expired(),
            "balance_cents": None,
            "status": "disconnected",
        }

        # 1. Exchange status (unauthenticated endpoint — tests basic connectivity)
        try:
            exchange = self.get_exchange_status()
            report["exchange_active"] = exchange.get("exchange_active", False)
            report["trading_active"] = exchange.get("trading_active", False)
        except Exception as exc:
            logger.warning("Health check: exchange status failed — %s", exc)
            return report

        # 2. Balance (authenticated endpoint — proves signing is working)
        try:
            balance = self.get_balance()
            report["balance_cents"] = balance.get("balance")
            report["status"] = "healthy"
        except Exception as exc:
            logger.warning("Health check: balance call failed — %s", exc)
            report["status"] = "degraded"

        return report

    # ---- session info ----

    def session_info(self) -> dict:
        """Return a snapshot of the current session timing."""
        age = self._session_age_sec()
        remaining = max(0, SESSION_LIFETIME_SEC - age)
        return {
            "authenticated": self._is_authenticated,
            "environment": self.environment,
            "base_url": self.base_url,
            "session_age_sec": round(age, 1),
            "session_remaining_sec": round(remaining, 1),
            "needs_refresh": self.needs_refresh(),
            "is_expired": self.is_session_expired(),
        }

    def __repr__(self) -> str:
        state = "authenticated" if self._is_authenticated else "not connected"
        return f"<KalshiAuthClient env={self.environment} {state}>"


# ---------------------------------------------------------------------------
# Quick smoke test when run directly
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    )

    print("=" * 60)
    print("Kalshi Auth Client — Quick Smoke Test")
    print("=" * 60)

    client = KalshiAuthClient()
    print(f"\nClient: {client}")
    print(f"\nSession info:\n  {client.session_info()}")

    print("\nExchange status:")
    status = client.get_exchange_status()
    for k, v in status.items():
        print(f"  {k}: {v}")

    print("\nAccount balance:")
    balance = client.get_balance()
    print(f"  {balance.get('balance', 0) / 100:.2f} USD")

    print("\nHealth check:")
    health = client.health_check()
    for k, v in health.items():
        print(f"  {k}: {v}")

    print("\n✓ Smoke test complete")
