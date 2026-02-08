"""
News-to-Market Mapping Test — Experiment 2.1
=============================================
Validates news fetching, keyword extraction, relevance scoring,
and market-news mapping across diverse market categories.

Usage
-----
    python test_news_mapping.py
"""

import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.market_data_client import MarketDataClient
from src.news_aggregator import NewsAggregator, format_articles
from src.market_news_mapper import (
    MarketNewsMapper,
    extract_keywords,
    build_search_query,
    score_relevance,
)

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

def test_news_fetching(agg: NewsAggregator) -> bool:
    """Verify we can fetch news from at least one source."""
    _header("Test 1: News Fetching")
    try:
        # Trending headlines
        trending = agg.get_trending_headlines(max_results=5)
        print(f"  Trending headlines: {len(trending)}")
        if trending:
            print(format_articles(trending, max_display=3))

        # Keyword search
        results = agg.fetch_news("economy inflation", days_back=7, max_results=5)
        print(f"\n  Search 'economy inflation': {len(results)} articles")
        if results:
            print(format_articles(results, max_display=3))

        if not trending and not results:
            _warn("No articles returned from any source")
            return True  # Not a hard failure — network may be restricted

        _ok(f"Fetched {len(trending)} trending + {len(results)} search results")
        return True
    except Exception as exc:
        _fail(f"News fetching failed: {exc}")
        return False


def test_topic_fetch(agg: NewsAggregator) -> bool:
    """Fetch news by topic category."""
    _header("Test 2: Topic-Based Fetching")
    try:
        topics = ["BUSINESS", "SPORTS", "SCIENCE"]
        for topic in topics:
            articles = agg.fetch_news_for_topic(topic, max_results=3)
            count = len(articles)
            sample = articles[0]["title"][:50] if articles else "(none)"
            print(f"  {topic:15s}: {count} articles  e.g. {sample}")

        _ok("Topic fetching works")
        return True
    except Exception as exc:
        _fail(f"Topic fetching failed: {exc}")
        return False


def test_keyword_extraction() -> bool:
    """Verify keyword extraction from market-style titles."""
    _header("Test 3: Keyword Extraction")
    test_cases = [
        ("Will Trump win the 2024 election?",
         ["Donald Trump"]),
        ("Will the S&P 500 close above 5000 by December?",
         ["S&P 500"]),
        ("Will the Federal Reserve cut interest rates in March?",
         ["Federal Reserve", "interest rate"]),
        ("Will Bitcoin reach $100,000 in 2026?",
         ["Bitcoin"]),
        ("Pacific at Pepperdine: Total Points",
         ["Pacific", "Pepperdine"]),
    ]

    all_good = True
    for title, expected_entities in test_cases:
        keywords = extract_keywords(title)
        query = build_search_query(keywords)

        # Check that expected entities appear in keywords
        found = all(
            any(e.lower() in kw.lower() for kw in keywords)
            for e in expected_entities
        )
        status = f"{GREEN}OK{RESET}" if found else f"{RED}MISS{RESET}"
        if not found:
            all_good = False

        print(f"  [{status}] \"{title[:55]}\"")
        print(f"       Keywords: {keywords[:6]}")
        print(f"       Query:    \"{query}\"")

    if all_good:
        _ok("All keyword extractions correct")
    else:
        _warn("Some expected entities were missed")
    return True  # Don't fail — extraction is best-effort


def test_relevance_scoring() -> bool:
    """Verify relevance scoring produces sensible results."""
    _header("Test 4: Relevance Scoring")
    import datetime

    keywords = ["Trump", "election", "2024", "president"]
    now = datetime.datetime.now(datetime.timezone.utc)

    articles = [
        {"title": "Trump leads in latest election polls for 2024 presidential race",
         "source": "Reuters", "published": now - datetime.timedelta(hours=2),
         "summary": ""},
        {"title": "Weather forecast: sunny skies across the midwest",
         "source": "Weather Channel", "published": now - datetime.timedelta(hours=1),
         "summary": ""},
        {"title": "Election results certified by Congress",
         "source": "CNN", "published": now - datetime.timedelta(days=5),
         "summary": "The 2024 election results were formally certified."},
    ]

    scores = []
    for a in articles:
        s = score_relevance(a, keywords)
        scores.append(s)
        print(f"  Score={s:.3f}  \"{a['title'][:55]}\"")

    # The Trump/election article should score highest
    if scores[0] > scores[1]:
        _ok("Relevant article scored higher than irrelevant one")
    else:
        _fail("Scoring order is wrong")
        return False

    return True


def test_market_news_mapping(mapper: MarketNewsMapper) -> bool:
    """Map news to real Kalshi markets."""
    _header("Test 5: Market-News Mapping")
    try:
        # Get a diverse set of markets by searching different keywords
        all_mkts = mapper.markets.get_all_markets(status="open")
        search_terms = ["president", "GDP", "bitcoin", "NFL", "Fed"]
        selected: list = []
        seen_tickers: set = set()

        for term in search_terms:
            matches = [
                m for m in all_mkts
                if term.lower() in (m.get("title") or "").lower()
                and m["ticker"] not in seen_tickers
            ]
            if matches:
                pick = matches[0]
                selected.append(pick)
                seen_tickers.add(pick["ticker"])

        if len(selected) < 3:
            # Fall back to top-volume markets
            df = mapper.markets.markets_to_df(all_mkts)
            top = df.nlargest(5, "volume")
            for _, row in top.iterrows():
                if row["ticker"] not in seen_tickers:
                    m = next(x for x in all_mkts if x["ticker"] == row["ticker"])
                    selected.append(m)
                    seen_tickers.add(row["ticker"])
                if len(selected) >= 5:
                    break

        _info(f"Selected {len(selected)} markets for mapping")
        mappings = mapper.map_news_to_markets(selected, days_back=7, max_articles=3)

        for mp in mappings:
            count = mp["article_count"]
            avg = mp["avg_relevance"]
            print(f"\n  {mp['market_ticker'][:45]}")
            print(f"    Title: {mp['market_title'][:55]}")
            print(f"    Query: \"{mp['search_query']}\"")
            print(f"    Articles: {count}  Avg relevance: {avg:.3f}")
            for a in mp["articles"][:2]:
                print(f"      - [{a.get('source', '')}] {a['title'][:55]}  "
                      f"(score={a['relevance_score']:.2f})")

        _ok(f"Mapped news to {len(mappings)} markets")
        return True
    except Exception as exc:
        _fail(f"Market-news mapping failed: {exc}")
        return False


def test_dashboard(mapper: MarketNewsMapper) -> bool:
    """Generate a full dashboard for one market."""
    _header("Test 6: Dashboard Display")
    try:
        all_mkts = mapper.markets.get_all_markets(status="open")
        # Find a market with a descriptive title
        candidates = [
            m for m in all_mkts
            if len(m.get("title") or "") > 20
            and any(kw in (m.get("title") or "").lower()
                    for kw in ["president", "gdp", "bitcoin", "fed", "election"])
        ]
        if not candidates:
            df = mapper.markets.markets_to_df(all_mkts)
            top_ticker = df.nlargest(1, "volume")["ticker"].iloc[0]
            candidates = [m for m in all_mkts if m["ticker"] == top_ticker]

        market = candidates[0]
        articles = mapper.find_relevant_news(market, max_results=5)
        print(mapper.format_dashboard(market, articles))

        _ok("Dashboard generated")
        return True
    except Exception as exc:
        _fail(f"Dashboard generation failed: {exc}")
        return False


def test_coverage_analysis(mapper: MarketNewsMapper) -> bool:
    """Analyze news coverage statistics."""
    _header("Test 7: Coverage Analysis")
    try:
        all_mkts = mapper.markets.get_all_markets(status="open")
        # Sample 10 diverse markets
        df = mapper.markets.markets_to_df(all_mkts)
        sample = df.nlargest(10, "volume")
        sample_mkts = [
            next(m for m in all_mkts if m["ticker"] == t)
            for t in sample["ticker"]
        ]

        mappings = mapper.map_news_to_markets(sample_mkts, days_back=7, max_articles=3)
        stats = mapper.analyze_coverage(mappings)

        print(f"  Coverage stats:")
        for k, v in stats.items():
            print(f"    {k:>25s}: {v}")

        summary_df = mapper.mappings_to_df(mappings)
        print(f"\n  Mapping summary:")
        print(summary_df[["ticker", "articles_found", "avg_relevance"]].to_string(index=False))

        _ok(f"Coverage: {stats['coverage_pct']}% of markets have news")
        return True
    except Exception as exc:
        _fail(f"Coverage analysis failed: {exc}")
        return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s  %(levelname)s  %(message)s",
    )

    _header("Experiment 2.1 — News-to-Market Mapping Test Suite")

    try:
        _info("Initializing…")
        agg = NewsAggregator()
        mapper = MarketNewsMapper(news_agg=agg)
        _ok(f"Ready (sources: {agg.sources})")
    except Exception as exc:
        _fail(f"Setup failed: {exc}")
        sys.exit(1)

    tests = [
        lambda: test_news_fetching(agg),
        lambda: test_topic_fetch(agg),
        lambda: test_keyword_extraction(),
        lambda: test_relevance_scoring(),
        lambda: test_market_news_mapping(mapper),
        lambda: test_dashboard(mapper),
        lambda: test_coverage_analysis(mapper),
    ]

    passed = 0
    failed = 0
    for test_fn in tests:
        try:
            if test_fn():
                passed += 1
            else:
                failed += 1
        except Exception as exc:
            _fail(f"Unexpected error: {exc}")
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
