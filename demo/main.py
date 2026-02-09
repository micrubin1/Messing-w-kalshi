"""
Kalshi Market Data Explorer — Quick Demo Backend
=================================================
Serves live Kalshi market data via a simple FastAPI app.
Uses the existing src/ client library for real API access.

Run:  python demo/main.py
Then: open http://localhost:8000 in your browser
"""

import os
import sys

# Add project root to path so we can import src/
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.chdir(os.path.join(os.path.dirname(__file__), ".."))

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from src.market_data_client import MarketDataClient
from src.historical_data_client import HistoricalDataClient
from src.news_aggregator import NewsAggregator
from src.market_news_mapper import MarketNewsMapper
from src.sentiment_analyzer import SentimentAnalyzer

app = FastAPI(title="Kalshi Data Explorer")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def no_cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response

# Initialize clients once at startup (shared auth session)
mdc = MarketDataClient()
hdc = HistoricalDataClient(auth_client=mdc.auth)
agg = NewsAggregator()
mapper = MarketNewsMapper(market_client=mdc, news_agg=agg)
sa = SentimentAnalyzer()


def _fp(val):
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/")
def serve_frontend():
    return FileResponse(os.path.join(os.path.dirname(__file__), "index.html"))


@app.get("/api/markets")
def get_markets():
    """Return top politics markets by volume."""
    politics_series = mdc.get_series(category="Politics")
    politics_kx = {"KX" + s["ticker"] for s in politics_series}

    # Paginate open events with nested markets, filter to politics
    politics_mkts = []
    cursor = None
    for _ in range(100):
        page = mdc.get_events(
            limit=200, cursor=cursor, status="open",
            with_nested_markets=True,
        )
        for e in page.get("events", []):
            if e.get("series_ticker") in politics_kx:
                for m in e.get("markets", []):
                    if m.get("status") == "active":
                        politics_mkts.append(m)
        cursor = page.get("cursor")
        if not cursor:
            break

    df = mdc.markets_to_df(politics_mkts)
    if df.empty:
        return []
    top = df.nlargest(20, "volume")

    results = []
    for _, row in top.iterrows():
        results.append({
            "ticker": row["ticker"],
            "title": row["title"],
            "last_price": row["last_price"],
            "volume": row["volume"],
        })
    return results


@app.get("/api/market/{ticker}")
def get_market_detail(ticker: str):
    """Full detail for a single market: price, orderbook, news, sentiment."""
    # Market data
    m = mdc.get_market_details(ticker)
    yes_bid = _fp(m.get("yes_bid_dollars"))
    yes_ask = _fp(m.get("yes_ask_dollars"))
    spread = round(yes_ask - yes_bid, 4) if yes_bid and yes_ask else None

    # Price history (7 days)
    price_df = hdc.get_price_history(ticker, days=7, interval="1d")
    price_history = []
    if not price_df.empty and "close" in price_df.columns:
        for _, row in price_df.dropna(subset=["close"]).iterrows():
            price_history.append({
                "date": row["timestamp"].strftime("%b %d"),
                "close": round(row["close"], 4),
                "volume": row.get("volume", 0),
            })

    # News + sentiment
    articles_data = []
    avg_sentiment = None
    try:
        articles = mapper.find_relevant_news(m, days_back=7, max_results=5)
        analyzed = sa.batch_analyze(articles)
        scores = [a.get("sentiment", {}).get("score", 0) for a in analyzed]
        avg_sentiment = round(sum(scores) / len(scores), 4) if scores else 0

        for a in analyzed:
            s = a.get("sentiment", {})
            articles_data.append({
                "title": a["title"],
                "source": a.get("source", ""),
                "sentiment_score": round(s.get("score", 0), 3),
                "sentiment_label": s.get("label", "neutral"),
                "relevance": a.get("relevance_score", 0),
            })
    except Exception:
        pass

    return {
        "ticker": ticker,
        "title": m.get("title", ""),
        "status": m.get("status", ""),
        "yes_bid": yes_bid,
        "yes_ask": yes_ask,
        "spread": spread,
        "last_price": _fp(m.get("last_price_dollars")),
        "volume": _fp(m.get("volume_fp")),
        "volume_24h": _fp(m.get("volume_24h_fp")),
        "open_interest": _fp(m.get("open_interest_fp")),
        "price_history": price_history,
        "news": articles_data,
        "avg_sentiment": avg_sentiment,
    }


if __name__ == "__main__":
    import uvicorn
    print("\n  Kalshi Data Explorer running at http://localhost:8000\n")
    uvicorn.run(app, host="0.0.0.0", port=8000)
