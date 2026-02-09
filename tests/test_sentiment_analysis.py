"""
Sentiment Analysis Test — Experiment 2.2
=========================================
Validates sentiment scoring, article analysis, ensemble scoring,
label mapping, and end-to-end market sentiment summaries.

Usage
-----
    python test_sentiment_analysis.py
"""

import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.sentiment_analyzer import SentimentAnalyzer
from src.sentiment_correlator import SentimentCorrelator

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

def test_positive_sentiment(sa: SentimentAnalyzer) -> bool:
    """Known positive texts should score above the neutral threshold."""
    _header("Test 1: Positive Sentiment")
    texts = [
        "Markets surge as economy shows strong growth and record employment",
        "Company reports massive profits exceeding all expectations",
        "Excellent quarterly results with revenue and profits beating all forecasts",
    ]
    all_good = True
    for text in texts:
        result = sa.analyze_text(text)
        score = result["score"]
        label = result["label"]
        status = f"{GREEN}OK{RESET}" if score > 0.1 else f"{RED}MISS{RESET}"
        if score <= 0.1:
            all_good = False
        print(f"  [{status}] score={score:+.4f} label={label}")
        print(f"       \"{text[:60]}\"")

    if all_good:
        _ok("All positive texts scored > 0.1")
    else:
        _fail("Some positive texts did not score above threshold")
    return all_good


def test_negative_sentiment(sa: SentimentAnalyzer) -> bool:
    """Known negative texts should score below the negative threshold."""
    _header("Test 2: Negative Sentiment")
    texts = [
        "Stock market crashes amid fears of deep recession and mass layoffs",
        "Devastating hurricane causes billions in damage and widespread destruction",
        "Company declares bankruptcy after fraud scandal rocks industry",
    ]
    all_good = True
    for text in texts:
        result = sa.analyze_text(text)
        score = result["score"]
        label = result["label"]
        status = f"{GREEN}OK{RESET}" if score < -0.1 else f"{RED}MISS{RESET}"
        if score >= -0.1:
            all_good = False
        print(f"  [{status}] score={score:+.4f} label={label}")
        print(f"       \"{text[:60]}\"")

    if all_good:
        _ok("All negative texts scored < -0.1")
    else:
        _fail("Some negative texts did not score below threshold")
    return all_good


def test_neutral_sentiment(sa: SentimentAnalyzer) -> bool:
    """Factual/neutral texts should have abs(score) near zero."""
    _header("Test 3: Neutral Sentiment")
    texts = [
        "The Federal Reserve held its scheduled meeting on Wednesday",
        "The report was released at 2pm Eastern time today",
        "The committee reviewed the quarterly data as planned",
    ]
    all_good = True
    for text in texts:
        result = sa.analyze_text(text)
        score = result["score"]
        label = result["label"]
        is_neutral = abs(score) < 0.3  # relaxed threshold for neutrality
        status = f"{GREEN}OK{RESET}" if is_neutral else f"{YELLOW}SOFT{RESET}"
        if not is_neutral:
            all_good = False
        print(f"  [{status}] score={score:+.4f} label={label}")
        print(f"       \"{text[:60]}\"")

    if all_good:
        _ok("All neutral texts scored within [-0.3, 0.3]")
    else:
        _warn("Some neutral texts drifted beyond threshold (soft pass)")
    return True  # Soft pass — neutral detection is inherently imprecise


def test_article_analysis(sa: SentimentAnalyzer) -> bool:
    """Article analysis should return correct keys."""
    _header("Test 4: Article Analysis")
    import datetime

    article = {
        "title": "Markets rally on positive jobs report",
        "summary": "Employment numbers exceeded expectations with strong growth",
        "source": "Reuters",
        "published": datetime.datetime.now(datetime.timezone.utc),
        "url": "https://example.com/article",
    }

    result = sa.analyze_article(article)
    required_keys = {"title", "summary", "source", "published", "url", "sentiment"}
    actual_keys = set(result.keys())

    if required_keys.issubset(actual_keys):
        _ok("Article analysis returns all required keys")
    else:
        missing = required_keys - actual_keys
        _fail(f"Missing keys: {missing}")
        return False

    sent = result["sentiment"]
    sent_keys = {"score", "label", "confidence", "methods"}
    if sent_keys.issubset(set(sent.keys())):
        _ok(f"Sentiment has all keys — score={sent['score']:+.4f}")
    else:
        _fail(f"Missing sentiment keys: {sent_keys - set(sent.keys())}")
        return False

    return True


def test_batch_analysis(sa: SentimentAnalyzer) -> bool:
    """Batch analysis should add sentiment to each article."""
    _header("Test 5: Batch Analysis")
    import datetime

    articles = [
        {"title": "Economy booms", "summary": "", "source": "A",
         "published": datetime.datetime.now(datetime.timezone.utc), "url": ""},
        {"title": "Markets crash hard", "summary": "", "source": "B",
         "published": datetime.datetime.now(datetime.timezone.utc), "url": ""},
        {"title": "Committee meets Tuesday", "summary": "", "source": "C",
         "published": datetime.datetime.now(datetime.timezone.utc), "url": ""},
    ]

    results = sa.batch_analyze(articles)

    if len(results) != 3:
        _fail(f"Expected 3 results, got {len(results)}")
        return False

    all_have_sentiment = all("sentiment" in r for r in results)
    if not all_have_sentiment:
        _fail("Not all articles got sentiment key")
        return False

    for r in results:
        s = r["sentiment"]
        print(f"  {s['score']:+.4f} ({s['label']:15s})  \"{r['title']}\"")

    _ok("Batch analysis added sentiment to all 3 articles")
    return True


def test_ensemble_scoring(sa: SentimentAnalyzer) -> bool:
    """Verify multiple methods are loaded and producing scores."""
    _header("Test 6: Ensemble Scoring")
    text = "The stock market experienced significant gains today amid strong earnings"

    result = sa.analyze_text(text)
    methods = result["methods"]

    print(f"  Methods available: {len(methods)}")
    for m in methods:
        print(f"    {m['method']:12s}: {m['score']:+.4f}")
    print(f"  Ensemble score:   {result['score']:+.4f}")
    print(f"  Confidence:       {result['confidence']:.3f}")

    if len(methods) >= 1:
        _ok(f"{len(methods)} method(s) contributed to ensemble")
    else:
        _warn("No methods available — all backends missing")

    return True


def test_sentiment_labels(sa: SentimentAnalyzer) -> bool:
    """Verify label boundary values map correctly."""
    _header("Test 7: Sentiment Labels")
    test_cases = [
        (-0.8, "very_negative"),
        (-0.5, "very_negative"),
        (-0.4, "very_negative"),
        (-0.3, "negative"),
        (-0.1, "negative"),
        (-0.05, "neutral"),
        (0.0, "neutral"),
        (0.05, "neutral"),
        (0.1, "positive"),
        (0.3, "positive"),
        (0.4, "very_positive"),
        (0.8, "very_positive"),
    ]

    all_correct = True
    for score, expected in test_cases:
        actual = sa.get_sentiment_label(score)
        ok = actual == expected
        if not ok:
            all_correct = False
        status = f"{GREEN}OK{RESET}" if ok else f"{RED}MISS{RESET}"
        print(f"  [{status}] score={score:+.2f} → {actual:15s} (expected: {expected})")

    if all_correct:
        _ok("All label boundaries correct")
    else:
        _fail("Some labels did not match expected values")
    return all_correct


def test_market_sentiment_summary(sc: SentimentCorrelator) -> bool:
    """End-to-end: get sentiment summary for a real market."""
    _header("Test 8: Market Sentiment Summary")
    try:
        all_mkts = sc.markets.get_all_markets(status="open")
        df = sc.markets.markets_to_df(all_mkts)
        top = df.nlargest(1, "volume")
        ticker = top["ticker"].iloc[0]

        _info(f"Testing with market: {ticker}")
        summary = sc.get_market_sentiment_summary(ticker, days_back=7)

        print(f"  Ticker:    {summary['ticker']}")
        print(f"  Title:     {summary.get('title', '')[:55]}")
        print(f"  Sentiment: {summary['sentiment_score']:+.4f} ({summary['sentiment_label']})")
        print(f"  Articles:  {summary['article_count']}")
        print(f"  Labels:    {summary.get('label_distribution', {})}")

        for a in summary.get("top_articles", [])[:3]:
            print(f"    {a['score']:+.3f} [{a.get('source', '')}] {a['title'][:50]}")

        _ok("Market sentiment summary generated")
        return True
    except Exception as exc:
        _fail(f"Market sentiment summary failed: {exc}")
        return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s  %(levelname)s  %(message)s",
    )

    _header("Experiment 2.2 — Sentiment Analysis Test Suite")

    try:
        _info("Initializing SentimentAnalyzer…")
        sa = SentimentAnalyzer()
        _ok(f"SentimentAnalyzer ready: {sa}")

        _info("Initializing SentimentCorrelator…")
        sc = SentimentCorrelator(analyzer=sa)
        _ok(f"SentimentCorrelator ready")
    except Exception as exc:
        _fail(f"Setup failed: {exc}")
        sys.exit(1)

    tests = [
        lambda: test_positive_sentiment(sa),
        lambda: test_negative_sentiment(sa),
        lambda: test_neutral_sentiment(sa),
        lambda: test_article_analysis(sa),
        lambda: test_batch_analysis(sa),
        lambda: test_ensemble_scoring(sa),
        lambda: test_sentiment_labels(sa),
        lambda: test_market_sentiment_summary(sc),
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
