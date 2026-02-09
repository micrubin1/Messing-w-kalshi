"""
Sentiment Correlator — Experiment 2.2
======================================
Correlates news sentiment with Kalshi market price movements to
assess whether sentiment has predictive value for prediction markets.

Approach
--------
1. Fetch news articles for a market (via MarketNewsMapper).
2. Score each article's sentiment (via SentimentAnalyzer).
3. Retrieve price history (via HistoricalDataClient).
4. Align article timestamps to price candles and pair
   ``(sentiment_score, price_change_pct)``.
5. Compute Pearson and Spearman correlations + directional accuracy.

Lead-time analysis
------------------
By shifting article timestamps forward (e.g. +6h, +24h), we can test
whether sentiment *leads* price changes — i.e. does today's negative
news predict tomorrow's price drop?
"""

import logging
import math
import time
from typing import Dict, List, Optional, Tuple

import pandas as pd

from .historical_data_client import HistoricalDataClient
from .market_data_client import MarketDataClient
from .market_news_mapper import MarketNewsMapper
from .news_aggregator import NewsAggregator
from .sentiment_analyzer import SentimentAnalyzer

logger = logging.getLogger("sentiment_correlator")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _pearson_manual(pairs: List[Tuple[float, float]]) -> Optional[float]:
    """Compute Pearson correlation without scipy (fallback).

    Parameters
    ----------
    pairs : list of (x, y) tuples

    Returns
    -------
    float or None
        Pearson r, or None if undetermined.
    """
    n = len(pairs)
    if n < 3:
        return None
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    cov = sum((x - mean_x) * (y - mean_y) for x, y in pairs) / n
    std_x = (sum((x - mean_x) ** 2 for x in xs) / n) ** 0.5
    std_y = (sum((y - mean_y) ** 2 for y in ys) / n) ** 0.5
    if std_x == 0 or std_y == 0:
        return None
    return cov / (std_x * std_y)


# ---------------------------------------------------------------------------
# Main class
# ---------------------------------------------------------------------------

class SentimentCorrelator:
    """Correlates news sentiment with market price movements.

    Parameters
    ----------
    market_client : MarketDataClient, optional
        Reuses existing auth session if provided.
    historical_client : HistoricalDataClient, optional
        For price data.
    news_agg : NewsAggregator, optional
        For fetching news.
    mapper : MarketNewsMapper, optional
        For market-to-news mapping.
    analyzer : SentimentAnalyzer, optional
        For sentiment scoring.
    """

    def __init__(
        self,
        market_client: Optional[MarketDataClient] = None,
        historical_client: Optional[HistoricalDataClient] = None,
        news_agg: Optional[NewsAggregator] = None,
        mapper: Optional[MarketNewsMapper] = None,
        analyzer: Optional[SentimentAnalyzer] = None,
    ):
        self.markets = market_client or MarketDataClient()
        self.historical = historical_client or HistoricalDataClient(
            auth_client=self.markets.auth,
        )
        self.news = news_agg or NewsAggregator()
        self.mapper = mapper or MarketNewsMapper(
            market_client=self.markets, news_agg=self.news,
        )
        self.analyzer = analyzer or SentimentAnalyzer()

    # ------------------------------------------------------------------
    # Core correlation
    # ------------------------------------------------------------------

    def correlate_sentiment_with_price(
        self,
        ticker: str,
        days_back: int = 14,
        price_interval: str = "1d",
        max_articles: int = 20,
    ) -> Dict:
        """Run full sentiment-price correlation for a single market.

        Parameters
        ----------
        ticker : str
            Kalshi market ticker.
        days_back : int
            How many days of news + price data to analyse.
        price_interval : str
            Candlestick interval: ``"1h"`` or ``"1d"``.
        max_articles : int
            Maximum articles to fetch for this market.

        Returns
        -------
        dict
            Keys: ticker, article_count, avg_sentiment, correlation
            (dict with pearson, spearman, directional_accuracy),
            articles (list of analyzed articles).
        """
        # 1. Get the market dict
        all_mkts = self.markets.get_all_markets(status="open")
        market = None
        for m in all_mkts:
            if m.get("ticker") == ticker:
                market = m
                break
        if market is None:
            logger.warning("Market %s not found", ticker)
            return {
                "ticker": ticker,
                "article_count": 0,
                "avg_sentiment": 0.0,
                "correlation": None,
                "articles": [],
            }

        # 2. Fetch + score news
        articles = self.mapper.find_relevant_news(
            market, days_back=days_back, max_results=max_articles,
        )
        analyzed = self.analyzer.batch_analyze(articles)

        # 3. Fetch price data
        price_df = self.historical.get_price_history(
            ticker, days=days_back, interval=price_interval,
        )

        # 4. Align + correlate
        pairs = self._align_sentiment_price(analyzed, price_df)
        correlation = self._compute_correlation(pairs)

        # Average sentiment
        scores = [
            a.get("sentiment", {}).get("score", 0.0) for a in analyzed
        ]
        avg_sent = round(sum(scores) / len(scores), 4) if scores else 0.0

        return {
            "ticker": ticker,
            "article_count": len(analyzed),
            "avg_sentiment": avg_sent,
            "correlation": correlation,
            "data_pairs": len(pairs),
            "articles": analyzed,
        }

    # ------------------------------------------------------------------
    # Alignment
    # ------------------------------------------------------------------

    def _align_sentiment_price(
        self,
        analyzed_articles: List[Dict],
        price_df: pd.DataFrame,
        lead_hours: float = 0,
    ) -> List[Tuple[float, float]]:
        """Pair each article's sentiment with the next price change.

        For each article, find the first price candle whose timestamp
        is >= article publish time (+ optional lead offset).  The
        price change is computed as the close-to-close percent change
        of that candle vs the previous one.

        Parameters
        ----------
        analyzed_articles : list of dict
            Articles with ``sentiment`` and ``published`` keys.
        price_df : DataFrame
            Candlestick data with ``timestamp`` and ``close`` columns.
        lead_hours : float
            Shift article timestamps forward by this many hours
            (for lead-time analysis).

        Returns
        -------
        list of (sentiment_score, price_change_pct) tuples
        """
        if price_df.empty or "close" not in price_df.columns:
            return []

        # Ensure we have price changes
        df = price_df.dropna(subset=["close"]).copy()
        if len(df) < 2:
            return []
        df["change_pct"] = df["close"].pct_change() * 100

        pairs: List[Tuple[float, float]] = []
        for article in analyzed_articles:
            pub = article.get("published")
            if pub is None:
                continue

            sent_score = article.get("sentiment", {}).get("score", 0.0)

            # Apply lead-time offset
            pub_ts = pub.timestamp() + lead_hours * 3600

            # Find first candle at or after the article's (shifted) time
            for idx in range(1, len(df)):
                candle_ts = df.iloc[idx]["timestamp"].timestamp()
                if candle_ts >= pub_ts:
                    change = df.iloc[idx]["change_pct"]
                    if not math.isnan(change):
                        pairs.append((sent_score, change))
                    break

        return pairs

    # ------------------------------------------------------------------
    # Correlation statistics
    # ------------------------------------------------------------------

    def _compute_correlation(
        self, pairs: List[Tuple[float, float]],
    ) -> Optional[Dict]:
        """Compute Pearson, Spearman, and directional accuracy.

        Parameters
        ----------
        pairs : list of (sentiment, price_change) tuples

        Returns
        -------
        dict or None
            None if fewer than 3 data points.
        """
        if len(pairs) < 3:
            return None

        xs = [p[0] for p in pairs]
        ys = [p[1] for p in pairs]

        # --- Pearson ---
        pearson = None
        pearson_p = None
        try:
            from scipy.stats import pearsonr
            r, p = pearsonr(xs, ys)
            pearson = round(r, 4)
            pearson_p = round(p, 4)
        except ImportError:
            pearson = _pearson_manual(pairs)
        except Exception as exc:
            logger.warning("Pearson correlation failed: %s", exc)
            pearson = _pearson_manual(pairs)

        # --- Spearman ---
        spearman = None
        spearman_p = None
        try:
            from scipy.stats import spearmanr
            r, p = spearmanr(xs, ys)
            spearman = round(r, 4)
            spearman_p = round(p, 4)
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("Spearman correlation failed: %s", exc)

        # --- Directional accuracy ---
        correct = 0
        total = 0
        for sent, price in pairs:
            if sent == 0 or price == 0:
                continue
            total += 1
            if (sent > 0 and price > 0) or (sent < 0 and price < 0):
                correct += 1
        directional = round(correct / total, 4) if total > 0 else None

        return {
            "pearson": pearson,
            "pearson_p": pearson_p,
            "spearman": spearman,
            "spearman_p": spearman_p,
            "directional_accuracy": directional,
            "n_pairs": len(pairs),
        }

    # ------------------------------------------------------------------
    # Lead-time analysis
    # ------------------------------------------------------------------

    def analyze_sentiment_lead_time(
        self,
        ticker: str,
        days_back: int = 14,
        lead_times_hours: Optional[List[int]] = None,
        price_interval: str = "1d",
        max_articles: int = 20,
    ) -> List[Dict]:
        """Test correlation at multiple lead-time offsets.

        This answers: "Does sentiment from N hours ago predict the
        current price movement?"

        Parameters
        ----------
        ticker : str
            Market ticker.
        days_back : int
            Days of data to analyse.
        lead_times_hours : list of int, optional
            Lead-time offsets to test (default [0, 1, 6, 12, 24, 48]).
        price_interval : str
            Candlestick interval.
        max_articles : int
            Maximum articles to fetch.

        Returns
        -------
        list of dict
            One entry per lead time, each with ``lead_hours`` and
            ``correlation`` keys.
        """
        if lead_times_hours is None:
            lead_times_hours = [0, 1, 6, 12, 24, 48]

        # Fetch data once
        all_mkts = self.markets.get_all_markets(status="open")
        market = None
        for m in all_mkts:
            if m.get("ticker") == ticker:
                market = m
                break
        if market is None:
            return []

        articles = self.mapper.find_relevant_news(
            market, days_back=days_back, max_results=max_articles,
        )
        analyzed = self.analyzer.batch_analyze(articles)

        price_df = self.historical.get_price_history(
            ticker, days=days_back, interval=price_interval,
        )

        results = []
        for lead in lead_times_hours:
            pairs = self._align_sentiment_price(
                analyzed, price_df, lead_hours=lead,
            )
            corr = self._compute_correlation(pairs)
            results.append({
                "lead_hours": lead,
                "data_pairs": len(pairs),
                "correlation": corr,
            })

        return results

    # ------------------------------------------------------------------
    # Quick summary
    # ------------------------------------------------------------------

    def get_market_sentiment_summary(
        self,
        ticker: str,
        days_back: int = 7,
        max_articles: int = 10,
    ) -> Dict:
        """Quick sentiment snapshot for a single market.

        Parameters
        ----------
        ticker : str
            Market ticker.
        days_back : int
            Days of news to look back.
        max_articles : int
            Maximum articles.

        Returns
        -------
        dict
            Keys: ticker, title, last_price, sentiment_score,
            sentiment_label, article_count, top_articles.
        """
        all_mkts = self.markets.get_all_markets(status="open")
        market = None
        for m in all_mkts:
            if m.get("ticker") == ticker:
                market = m
                break
        if market is None:
            return {"ticker": ticker, "error": "market_not_found"}

        articles = self.mapper.find_relevant_news(
            market, days_back=days_back, max_results=max_articles,
        )
        analyzed = self.analyzer.batch_analyze(articles)
        summary = self.analyzer.summarize_sentiments(analyzed)

        return {
            "ticker": ticker,
            "title": market.get("title", ""),
            "last_price": market.get("last_price", None),
            "sentiment_score": summary["avg_score"],
            "sentiment_label": summary["avg_label"],
            "article_count": summary["article_count"],
            "label_distribution": summary["label_distribution"],
            "top_articles": [
                {
                    "title": a.get("title", "")[:80],
                    "source": a.get("source", ""),
                    "score": a.get("sentiment", {}).get("score", 0.0),
                    "label": a.get("sentiment", {}).get("label", "neutral"),
                }
                for a in analyzed[:5]
            ],
        }

    # ------------------------------------------------------------------
    # Multi-market screening
    # ------------------------------------------------------------------

    def identify_high_correlation_markets(
        self,
        tickers: List[str],
        days_back: int = 14,
        min_articles: int = 3,
        price_interval: str = "1d",
    ) -> pd.DataFrame:
        """Screen multiple markets for sentiment-price correlation.

        Parameters
        ----------
        tickers : list of str
            Market tickers to screen.
        days_back : int
            Days of data to analyse.
        min_articles : int
            Minimum articles required to include a market.
        price_interval : str
            Candlestick interval.

        Returns
        -------
        DataFrame
            Sorted by absolute Pearson correlation descending.
            Columns: ticker, article_count, avg_sentiment,
            pearson, spearman, directional_accuracy.
        """
        rows = []
        for ticker in tickers:
            try:
                result = self.correlate_sentiment_with_price(
                    ticker,
                    days_back=days_back,
                    price_interval=price_interval,
                )
                if result["article_count"] < min_articles:
                    continue
                corr = result.get("correlation") or {}
                rows.append({
                    "ticker": ticker,
                    "article_count": result["article_count"],
                    "avg_sentiment": result["avg_sentiment"],
                    "pearson": corr.get("pearson"),
                    "spearman": corr.get("spearman"),
                    "directional_accuracy": corr.get("directional_accuracy"),
                    "data_pairs": corr.get("n_pairs", 0),
                })
            except Exception as exc:
                logger.warning("Skipping %s: %s", ticker, exc)

        if not rows:
            return pd.DataFrame()

        df = pd.DataFrame(rows)
        # Sort by absolute Pearson descending
        df["abs_pearson"] = df["pearson"].abs()
        df.sort_values("abs_pearson", ascending=False, inplace=True)
        df.drop(columns=["abs_pearson"], inplace=True)
        df.reset_index(drop=True, inplace=True)
        return df

    # ------------------------------------------------------------------
    # Repr
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"<SentimentCorrelator analyzer={self.analyzer!r} "
            f"via {self.markets.auth!r}>"
        )


# ---------------------------------------------------------------------------
# Quick smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    )

    print("=" * 60)
    print("Sentiment Correlator — Quick Smoke Test")
    print("=" * 60)

    sc = SentimentCorrelator()
    print(f"\n{sc}")

    # Find a liquid market
    all_mkts = sc.markets.get_all_markets(status="open")
    df_mkts = sc.markets.markets_to_df(all_mkts)
    top = df_mkts.nlargest(1, "volume")
    ticker = top["ticker"].iloc[0]
    print(f"\nUsing most-traded market: {ticker}")

    # Quick sentiment summary
    summary = sc.get_market_sentiment_summary(ticker, days_back=7)
    print(f"\n  Sentiment: {summary['sentiment_score']:+.4f} "
          f"({summary['sentiment_label']})")
    print(f"  Articles:  {summary['article_count']}")
    for a in summary.get("top_articles", [])[:3]:
        print(f"    {a['score']:+.3f} [{a['source']}] {a['title'][:55]}")

    print("\n✓ Smoke test complete")
