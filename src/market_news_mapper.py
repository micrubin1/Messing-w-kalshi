"""
Market-News Mapper — Experiment 2.1
====================================
Maps news articles to Kalshi markets by extracting keywords from
market titles and scoring news relevance.

Mapping pipeline
----------------
1. **Extract keywords** from a market's title/subtitle using simple
   text processing (stop-word removal, entity detection).
2. **Search for news** using those keywords via the NewsAggregator.
3. **Score relevance** of each article against the market using
   keyword overlap, recency, and title similarity.
4. **Rank and filter** — return the top-N most relevant articles.

Keyword extraction
------------------
Market titles follow predictable patterns:

    "Will the S&P 500 close above 5000?"
    → keywords: ["S&P 500", "close", "above", "5000"]
    → search query: "S&P 500"

    "Will Trump win the 2024 election?"
    → keywords: ["Trump", "win", "2024", "election"]
    → search query: "Trump election 2024"

We extract keywords by:
- Removing boilerplate prefixes ("Will…", "What will…", etc.)
- Removing common stop words
- Detecting multi-word entities (e.g. "S&P 500", "Federal Reserve")
- Keeping numbers, proper nouns, and domain-specific terms
"""

import datetime
import logging
import re
from typing import Dict, List, Optional

import pandas as pd

from .market_data_client import MarketDataClient
from .news_aggregator import NewsAggregator, format_articles

logger = logging.getLogger("market_news_mapper")

# ---------------------------------------------------------------------------
# Optional NLP: try to load spaCy at import time
# ---------------------------------------------------------------------------

_nlp = None  # will be set to a spaCy Language object if available

def _load_spacy():
    """Attempt to load the spaCy English model.  Returns the model or None."""
    global _nlp
    if _nlp is not None:
        return _nlp
    try:
        import spacy
        # Try the small model first (fastest), then medium
        for model in ("en_core_web_sm", "en_core_web_md"):
            try:
                _nlp = spacy.load(model)
                logger.info("spaCy model loaded: %s", model)
                return _nlp
            except OSError:
                continue
        logger.info("No spaCy model found — falling back to simple extraction")
    except ImportError:
        logger.info("spaCy not installed — falling back to simple extraction")
    return None

# ---------------------------------------------------------------------------
# Stop words and boilerplate patterns
# ---------------------------------------------------------------------------

# Words that don't add search value
STOP_WORDS = {
    "will", "the", "be", "is", "are", "was", "were", "a", "an", "of", "in",
    "on", "at", "to", "for", "and", "or", "not", "by", "from", "with",
    "this", "that", "it", "its", "do", "does", "did", "has", "have", "had",
    "what", "which", "who", "whom", "how", "when", "where", "than", "more",
    "less", "above", "below", "over", "under", "before", "after", "between",
    "during", "about", "into", "through", "each", "any", "all", "both",
    "few", "most", "other", "some", "such", "no", "nor", "only", "same",
    "so", "too", "very", "can", "could", "may", "might", "shall", "should",
    "would", "if", "then", "else", "but", "just", "also", "even",
    "his", "her", "he", "she", "they", "them", "their", "we", "us", "our",
    "my", "your", "up", "down", "out", "off", "yes", "no",
    "close", "closing", "open", "end", "reach", "hit", "go", "fall",
    "rise", "drop", "increase", "decrease", "happen", "occur", "remain",
    "stay", "win", "lose", "beat", "total", "points", "score",
}

# Boilerplate prefixes in market titles
TITLE_PREFIXES = [
    r"^will\s+",
    r"^what\s+will\s+",
    r"^how\s+many\s+",
    r"^how\s+much\s+",
    r"^is\s+",
    r"^are\s+",
    r"^does\s+",
    r"^do\s+",
]

# Multi-word entities to preserve as single keywords
KNOWN_ENTITIES = [
    "S&P 500", "S&P500", "Dow Jones", "Nasdaq 100",
    "Federal Reserve", "Fed funds", "interest rate",
    "Supreme Court", "White House", "United States",
    "United Kingdom", "European Union", "North Korea",
    "South Korea", "New York", "Los Angeles", "San Francisco",
    "Donald Trump", "Joe Biden", "Elon Musk",
    "Wall Street", "stock market", "crude oil", "natural gas",
    "Bitcoin", "Ethereum", "March Madness",
    "executive order", "government shutdown",
    "Super Bowl", "World Series", "World Cup",
    "Nobel Prize", "Academy Awards", "Grammy Awards",
    "climate change", "global warming",
]

# Map Kalshi event categories to Google News topic sections
CATEGORY_TOPIC_MAP = {
    "Politics": "NATION",
    "Elections": "NATION",
    "Economics": "BUSINESS",
    "Finance": "BUSINESS",
    "Financials": "BUSINESS",
    "Crypto": "TECHNOLOGY",
    "Companies": "BUSINESS",
    "Sports": "SPORTS",
    "Entertainment": "ENTERTAINMENT",
    "Science and Technology": "SCIENCE",
    "Health": "HEALTH",
    "Climate and Weather": "SCIENCE",
    "World": "WORLD",
}


# ---------------------------------------------------------------------------
# Keyword extraction
# ---------------------------------------------------------------------------

def extract_keywords(text: str) -> List[str]:
    """Extract meaningful search keywords from a market title.

    Returns a list of keywords ordered by likely importance.
    """
    if not text:
        return []

    cleaned = text

    # Remove boilerplate prefixes
    for pattern in TITLE_PREFIXES:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)

    # Remove trailing question marks and punctuation noise
    cleaned = cleaned.rstrip("?!.")

    # Detect known multi-word entities first
    found_entities: List[str] = []
    lower = cleaned.lower()
    for entity in KNOWN_ENTITIES:
        if entity.lower() in lower:
            found_entities.append(entity)
            # Remove the entity so we don't double-count its words
            lower = lower.replace(entity.lower(), " ")
            cleaned = re.sub(re.escape(entity), " ", cleaned, flags=re.IGNORECASE)

    # Tokenize remaining text
    tokens = re.findall(r"[A-Za-z&]+(?:'[a-z]+)?|\d+(?:\.\d+)?%?", cleaned)

    # Filter out stop words; keep tokens ≥ 2 chars
    keywords = [
        t for t in tokens
        if t.lower() not in STOP_WORDS and len(t) >= 2
    ]

    # Entities first, then remaining keywords
    return found_entities + keywords


def extract_keywords_nlp(text: str) -> List[str]:
    """Extract keywords using spaCy NER and POS tagging.

    This is smarter than the regex-based ``extract_keywords`` because it:

    1. **Named Entity Recognition (NER)** — automatically detects people,
       organisations, geo-political entities, dates, monetary values, and
       events without needing a hardcoded list.
    2. **POS tagging** — keeps proper nouns (NNP) and regular nouns (NN)
       that are likely to be meaningful search terms.
    3. **Noun-chunk merging** — preserves multi-word phrases like
       "Federal Reserve" or "March Madness" that spaCy identifies as
       single noun chunks.

    Falls back to ``extract_keywords()`` if spaCy is not available.
    """
    nlp = _load_spacy()
    if nlp is None:
        return extract_keywords(text)

    if not text:
        return []

    # Clean boilerplate prefixes before NLP processing
    cleaned = text
    for pattern in TITLE_PREFIXES:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.rstrip("?!.")

    doc = nlp(cleaned)

    # --- 1. Named entities (highest priority) ---
    # Keep entity types that are useful for news search
    useful_ent_labels = {
        "PERSON",     # People: "Trump", "Elon Musk"
        "ORG",        # Organisations: "Federal Reserve", "Apple"
        "GPE",        # Countries/cities: "United States", "Brazil"
        "NORP",       # Nationalities/groups: "Democrats", "NATO"
        "EVENT",      # Named events: "Super Bowl", "Olympics"
        "PRODUCT",    # Products: "Bitcoin", "iPhone"
        "WORK_OF_ART",# Titles: "Academy Awards"
        "LAW",        # Laws/treaties
        "FAC",        # Facilities/landmarks
        "LOC",        # Non-GPE locations: "Pacific Ocean"
    }

    entities: List[str] = []
    entity_spans = set()  # track char positions to avoid double-counting

    for ent in doc.ents:
        if ent.label_ in useful_ent_labels:
            entities.append(ent.text)
            entity_spans.update(range(ent.start, ent.end))

    # --- 2. Noun chunks (multi-word phrases not caught by NER) ---
    # e.g. "interest rate", "stock market", "price range"
    for chunk in doc.noun_chunks:
        # Skip if overlaps with an already-captured entity
        chunk_tokens = set(range(chunk.start, chunk.end))
        if chunk_tokens & entity_spans:
            continue
        # Keep chunks with 2+ meaningful words
        words = [t.text for t in chunk if not t.is_stop and len(t.text) >= 2]
        if len(words) >= 2:
            entities.append(chunk.text.strip())
            entity_spans.update(chunk_tokens)

    # --- 3. Individual nouns and proper nouns not in entities ---
    nouns: List[str] = []
    for token in doc:
        if token.i in entity_spans:
            continue
        if token.is_stop or token.is_punct or token.is_space:
            continue
        # Keep proper nouns, regular nouns, and numbers
        if token.pos_ in ("PROPN", "NOUN", "NUM") and len(token.text) >= 2:
            # Skip market-title filler words that POS tagger might keep
            if token.text.lower() not in STOP_WORDS:
                nouns.append(token.text)

    # --- 4. Also check for known entities the NER may have missed ---
    # (e.g. "S&P 500" is often not in spaCy's training data)
    lower = cleaned.lower()
    for entity in KNOWN_ENTITIES:
        if entity.lower() in lower:
            # Only add if not already captured
            if not any(entity.lower() in e.lower() for e in entities):
                entities.insert(0, entity)

    # Deduplicate while preserving order
    seen: set = set()
    result: List[str] = []
    for kw in entities + nouns:
        kw_lower = kw.lower()
        if kw_lower not in seen:
            seen.add(kw_lower)
            result.append(kw)

    return result


def build_search_query(keywords: List[str], max_terms: int = 5) -> str:
    """Combine keywords into a concise search query string."""
    # Take the most important terms (entities + first few keywords)
    terms = keywords[:max_terms]
    return " ".join(terms)


# ---------------------------------------------------------------------------
# Relevance scoring
# ---------------------------------------------------------------------------

def score_relevance(
    article: dict,
    keywords: List[str],
    market_close_time: Optional[datetime.datetime] = None,
) -> float:
    """Score how relevant a news article is to a market.

    Scoring components (0–1 scale each, summed and normalized):
    - **Keyword overlap** (0–0.6): fraction of market keywords found
      in the article title.
    - **Recency** (0–0.25): more recent articles score higher.
    - **Source quality** (0–0.15): known major sources get a small boost.

    Returns a float between 0.0 and 1.0.
    """
    if not keywords:
        return 0.0

    title_lower = article["title"].lower()
    summary_lower = (article.get("summary") or "").lower()
    text = f"{title_lower} {summary_lower}"

    # --- Keyword overlap (up to 0.60) ---
    matches = 0
    for kw in keywords:
        if kw.lower() in text:
            matches += 1
    keyword_score = (matches / len(keywords)) * 0.60

    # --- Recency (up to 0.25) ---
    recency_score = 0.0
    pub = article.get("published")
    if pub:
        age_hours = (
            datetime.datetime.now(datetime.timezone.utc) - pub
        ).total_seconds() / 3600
        if age_hours < 6:
            recency_score = 0.25
        elif age_hours < 24:
            recency_score = 0.20
        elif age_hours < 72:
            recency_score = 0.15
        elif age_hours < 168:  # 7 days
            recency_score = 0.10
        else:
            recency_score = 0.05

    # --- Source quality (up to 0.15) ---
    major_sources = {
        "reuters", "associated press", "ap news", "bloomberg",
        "cnbc", "cnn", "bbc", "nyt", "new york times",
        "washington post", "wall street journal", "wsj",
        "the guardian", "politico", "abc news", "nbc news",
        "cbs news", "fox news", "espn", "the athletic",
    }
    source_lower = article.get("source", "").lower()
    source_score = 0.15 if any(s in source_lower for s in major_sources) else 0.05

    total = keyword_score + recency_score + source_score
    return round(min(total, 1.0), 3)


# ---------------------------------------------------------------------------
# Main mapper class
# ---------------------------------------------------------------------------

class MarketNewsMapper:
    """Maps news articles to Kalshi markets.

    Parameters
    ----------
    market_client : MarketDataClient, optional
        For fetching market data.  Created from .env if not provided.
    news_agg : NewsAggregator, optional
        For fetching news.  Created with defaults if not provided.
    """

    def __init__(
        self,
        market_client: Optional[MarketDataClient] = None,
        news_agg: Optional[NewsAggregator] = None,
    ):
        self.markets = market_client or MarketDataClient()
        self.news = news_agg or NewsAggregator()

    # ---- keyword extraction ----

    def extract_market_keywords(
        self, market: dict, use_nlp: bool = True,
    ) -> List[str]:
        """Extract search keywords from a market dict.

        Parameters
        ----------
        use_nlp : bool
            If *True* (default), use spaCy NER + POS tagging for
            smarter entity detection.  Falls back to the simple
            regex method if spaCy is not installed.
        """
        title = market.get("title") or ""
        subtitle = market.get("yes_sub_title") or ""
        # Combine title and subtitle for richer keyword extraction
        combined = f"{title} {subtitle}".strip()
        if use_nlp:
            return extract_keywords_nlp(combined)
        return extract_keywords(combined)

    # ---- find news for a market ----

    def find_relevant_news(
        self,
        market: dict,
        days_back: int = 7,
        max_results: int = 10,
        min_relevance: float = 0.15,
    ) -> List[dict]:
        """Fetch and rank news articles relevant to a specific market.

        Returns a list of article dicts, each augmented with a
        ``relevance_score`` field, sorted by score descending.
        """
        keywords = self.extract_market_keywords(market)
        if not keywords:
            return []

        query = build_search_query(keywords)
        articles = self.news.fetch_news(
            query, days_back=days_back, max_results=max_results * 2,
        )

        # Score each article
        scored = []
        for a in articles:
            score = score_relevance(a, keywords)
            if score >= min_relevance:
                a_copy = dict(a)
                a_copy["relevance_score"] = score
                a_copy["matched_keywords"] = [
                    kw for kw in keywords
                    if kw.lower() in a["title"].lower()
                    or kw.lower() in (a.get("summary") or "").lower()
                ]
                scored.append(a_copy)

        scored.sort(key=lambda x: x["relevance_score"], reverse=True)
        return scored[:max_results]

    # ---- bulk mapping ----

    def map_news_to_markets(
        self,
        markets: List[dict],
        days_back: int = 7,
        max_articles: int = 5,
    ) -> List[dict]:
        """Map news to multiple markets at once.

        Returns a list of MarketNewsMapping dicts.
        """
        mappings = []
        for m in markets:
            ticker = m.get("ticker", "")
            title = m.get("title", "")
            keywords = self.extract_market_keywords(m)
            articles = self.find_relevant_news(
                m, days_back=days_back, max_results=max_articles,
            )

            mappings.append({
                "market_ticker": ticker,
                "market_title": title,
                "keywords": keywords,
                "search_query": build_search_query(keywords),
                "article_count": len(articles),
                "articles": articles,
                "avg_relevance": (
                    round(sum(a["relevance_score"] for a in articles) / len(articles), 3)
                    if articles else 0.0
                ),
                "top_relevance": articles[0]["relevance_score"] if articles else 0.0,
            })

        return mappings

    def mappings_to_df(self, mappings: List[dict]) -> pd.DataFrame:
        """Convert mapping results to a summary DataFrame."""
        rows = []
        for m in mappings:
            rows.append({
                "ticker": m["market_ticker"],
                "title": m["market_title"][:60],
                "keywords": ", ".join(m["keywords"][:5]),
                "search_query": m["search_query"],
                "articles_found": m["article_count"],
                "avg_relevance": m["avg_relevance"],
                "top_relevance": m["top_relevance"],
            })
        return pd.DataFrame(rows)

    # ---- dashboard display ----

    def format_dashboard(self, market: dict, articles: List[dict]) -> str:
        """Format a market + its news as a readable dashboard string."""
        lines = []
        title = market.get("title", market.get("ticker", "?"))
        ticker = market.get("ticker", "?")
        last = market.get("last_price_dollars") or market.get("last_price", "?")
        volume = market.get("volume_fp") or market.get("volume", "?")

        lines.append(f"  Market: {ticker}")
        lines.append(f"  Title:  {title}")
        try:
            lines.append(f"  Price:  ${float(last):.2f}")
        except (TypeError, ValueError):
            lines.append(f"  Price:  {last}")
        lines.append(f"  Volume: {volume}")
        lines.append("")

        if not articles:
            lines.append("  No relevant news found.")
        else:
            lines.append(f"  Related News ({len(articles)} articles):")
            for i, a in enumerate(articles, 1):
                score_pct = int(a.get("relevance_score", 0) * 100)
                age = ""
                pub = a.get("published")
                if pub:
                    delta = datetime.datetime.now(datetime.timezone.utc) - pub
                    age = f"{delta.days}d ago" if delta.days > 0 else f"{delta.seconds // 3600}h ago"
                src = f"[{a['source']}]" if a.get("source") else ""
                lines.append(
                    f"    {i}. {src:20s} {a['title'][:65]}"
                )
                lines.append(
                    f"       Relevance: {score_pct}%  |  {age}"
                )

        return "\n".join(lines)

    # ---- coverage analysis ----

    def analyze_coverage(self, mappings: List[dict]) -> dict:
        """Compute coverage statistics across all mappings."""
        total = len(mappings)
        if total == 0:
            return {"total_markets": 0}

        with_news = sum(1 for m in mappings if m["article_count"] > 0)
        all_counts = [m["article_count"] for m in mappings]
        all_relevance = [m["avg_relevance"] for m in mappings if m["avg_relevance"] > 0]

        return {
            "total_markets": total,
            "markets_with_news": with_news,
            "coverage_pct": round(with_news / total * 100, 1),
            "total_articles": sum(all_counts),
            "avg_articles_per_market": round(sum(all_counts) / total, 1),
            "avg_relevance": round(
                sum(all_relevance) / len(all_relevance), 3
            ) if all_relevance else 0,
            "markets_without_news": total - with_news,
        }

    # ---- repr ----

    def __repr__(self) -> str:
        return f"<MarketNewsMapper sources={self.news.sources}>"


# ---------------------------------------------------------------------------
# Quick smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    )

    print("=" * 60)
    print("Market-News Mapper — Quick Smoke Test")
    print("=" * 60)

    mapper = MarketNewsMapper()
    print(f"\n{mapper}")

    # Pick a few markets
    mkts = mapper.markets.get_all_markets(status="open")
    df = mapper.markets.markets_to_df(mkts)
    sample = df.nlargest(3, "volume")

    for _, row in sample.iterrows():
        ticker = row["ticker"]
        market = next(m for m in mkts if m["ticker"] == ticker)
        keywords = mapper.extract_market_keywords(market)
        print(f"\n  Keywords for '{row['title'][:50]}…':")
        print(f"    {keywords[:8]}")

        articles = mapper.find_relevant_news(market, max_results=3)
        print(f"\n{mapper.format_dashboard(market, articles)}")
        print("-" * 60)

    print("\n✓ Smoke test complete")
