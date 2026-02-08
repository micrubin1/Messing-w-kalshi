"""
News Aggregator — Experiment 2.1
=================================
Fetches news articles from multiple sources for use in market-news
mapping.  Designed to work out-of-the-box with **no API key** using
Google News RSS feeds, with optional NewsAPI support for richer data.

Sources
-------
1. **Google News RSS** (default) — No API key needed.  Parses the
   public RSS feed at ``news.google.com/rss/search?q=…``.
   Limited metadata (title, source, date, link) but zero setup.

2. **NewsAPI** (optional) — Richer results with summaries.  Requires
   a free API key from https://newsapi.org (100 req/day, 30-day
   history).  Set ``NEWSAPI_KEY`` in your ``.env`` to enable.

Architecture
------------
All sources implement a common interface and return a list of
``NewsArticle`` dicts.  The aggregator can query multiple sources
and merge/deduplicate results.
"""

import datetime
import hashlib
import html
import logging
import os
import re
import time
from typing import Dict, List, Optional
from urllib.parse import quote_plus

import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("news_aggregator")

# ---------------------------------------------------------------------------
# Data structure
# ---------------------------------------------------------------------------

def make_article(
    title: str,
    source: str = "",
    published: Optional[datetime.datetime] = None,
    url: str = "",
    summary: str = "",
    keywords: Optional[List[str]] = None,
) -> dict:
    """Create a standardised NewsArticle dict."""
    return {
        "title": title.strip(),
        "source": source.strip(),
        "published": published or datetime.datetime.now(datetime.timezone.utc),
        "url": url.strip(),
        "summary": summary.strip(),
        "keywords": keywords or [],
        # Stable ID for dedup
        "_id": hashlib.md5(f"{title}:{source}".encode()).hexdigest()[:12],
    }


# ---------------------------------------------------------------------------
# Source: Google News RSS
# ---------------------------------------------------------------------------

class GoogleNewsSource:
    """Fetch articles from Google News RSS feeds.

    No API key required.  Rate-limited to 1 request/second to be polite.
    """

    BASE = "https://news.google.com/rss/search"

    def __init__(self):
        self._last_request = 0.0

    def _rate_limit(self):
        elapsed = time.time() - self._last_request
        if elapsed < 1.0:
            time.sleep(1.0 - elapsed)
        self._last_request = time.time()

    def search(
        self,
        query: str,
        days_back: int = 7,
        max_results: int = 20,
    ) -> List[dict]:
        """Search Google News for *query* and return NewsArticle dicts."""
        self._rate_limit()

        # Build the RSS URL with a "when" filter
        when = f"{days_back}d"
        url = f"{self.BASE}?q={quote_plus(query)}+when:{when}&hl=en-US&gl=US&ceid=US:en"

        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning("Google News request failed for '%s': %s", query, exc)
            return []

        return self._parse_rss(resp.text, max_results)

    def trending(self, max_results: int = 20) -> List[dict]:
        """Fetch top/trending headlines."""
        self._rate_limit()
        url = "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en"
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning("Google News trending request failed: %s", exc)
            return []
        return self._parse_rss(resp.text, max_results)

    def topic(self, topic: str, max_results: int = 20) -> List[dict]:
        """Fetch news for a Google News topic section.

        Supported topics: WORLD, NATION, BUSINESS, TECHNOLOGY,
        ENTERTAINMENT, SPORTS, SCIENCE, HEALTH.
        """
        topic_upper = topic.upper()
        self._rate_limit()
        url = (
            f"https://news.google.com/rss/headlines/section/topic/"
            f"{topic_upper}?hl=en-US&gl=US&ceid=US:en"
        )
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning("Google News topic '%s' failed: %s", topic, exc)
            return []
        return self._parse_rss(resp.text, max_results)

    # ---- RSS parsing ----

    @staticmethod
    def _parse_rss(xml_text: str, max_results: int) -> List[dict]:
        """Parse RSS XML into NewsArticle dicts.

        We avoid adding feedparser as a dependency by doing simple
        regex parsing of the RSS <item> elements.
        """
        articles: List[dict] = []

        items = re.findall(r"<item>(.*?)</item>", xml_text, re.DOTALL)
        for item_xml in items[:max_results]:
            title = _extract_tag(item_xml, "title")
            link = _extract_tag(item_xml, "link")
            pub_date = _extract_tag(item_xml, "pubDate")
            source = _extract_tag(item_xml, "source")

            published = None
            if pub_date:
                try:
                    published = datetime.datetime.strptime(
                        pub_date, "%a, %d %b %Y %H:%M:%S %Z"
                    ).replace(tzinfo=datetime.timezone.utc)
                except ValueError:
                    pass

            if title:
                articles.append(make_article(
                    title=html.unescape(title),
                    source=html.unescape(source) if source else "",
                    published=published,
                    url=link or "",
                ))

        return articles


def _extract_tag(xml: str, tag: str) -> str:
    """Extract text content from a simple XML tag."""
    # Handle CDATA
    pattern = rf"<{tag}[^>]*>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</{tag}>"
    match = re.search(pattern, xml, re.DOTALL)
    if match:
        return match.group(1).strip()
    # Self-closing or content after tag on same line
    pattern2 = rf"<{tag}[^>]*>(.*?)$"
    match2 = re.search(pattern2, xml, re.MULTILINE)
    return match2.group(1).strip() if match2 else ""


# ---------------------------------------------------------------------------
# Source: NewsAPI (optional)
# ---------------------------------------------------------------------------

class NewsAPISource:
    """Fetch articles from NewsAPI.org (requires API key).

    Free tier: 100 requests/day, up to 30-day lookback.
    Set NEWSAPI_KEY in your .env to enable.
    """

    BASE = "https://newsapi.org/v2"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("NEWSAPI_KEY", "")
        self._last_request = 0.0

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def _rate_limit(self):
        elapsed = time.time() - self._last_request
        if elapsed < 1.0:
            time.sleep(1.0 - elapsed)
        self._last_request = time.time()

    def search(
        self,
        query: str,
        days_back: int = 7,
        max_results: int = 20,
    ) -> List[dict]:
        if not self.available:
            return []

        self._rate_limit()
        from_date = (
            datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(days=days_back)
        ).strftime("%Y-%m-%d")

        try:
            resp = requests.get(
                f"{self.BASE}/everything",
                params={
                    "q": query,
                    "from": from_date,
                    "sortBy": "relevancy",
                    "pageSize": min(max_results, 100),
                    "language": "en",
                    "apiKey": self.api_key,
                },
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            logger.warning("NewsAPI search failed for '%s': %s", query, exc)
            return []

        articles = []
        for a in data.get("articles", []):
            published = None
            if a.get("publishedAt"):
                try:
                    published = datetime.datetime.fromisoformat(
                        a["publishedAt"].replace("Z", "+00:00")
                    )
                except ValueError:
                    pass

            articles.append(make_article(
                title=a.get("title") or "",
                source=(a.get("source") or {}).get("name", ""),
                published=published,
                url=a.get("url") or "",
                summary=a.get("description") or "",
            ))

        return articles

    def trending(self, max_results: int = 20) -> List[dict]:
        if not self.available:
            return []

        self._rate_limit()
        try:
            resp = requests.get(
                f"{self.BASE}/top-headlines",
                params={
                    "country": "us",
                    "pageSize": min(max_results, 100),
                    "apiKey": self.api_key,
                },
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            logger.warning("NewsAPI trending failed: %s", exc)
            return []

        articles = []
        for a in data.get("articles", []):
            published = None
            if a.get("publishedAt"):
                try:
                    published = datetime.datetime.fromisoformat(
                        a["publishedAt"].replace("Z", "+00:00")
                    )
                except ValueError:
                    pass
            articles.append(make_article(
                title=a.get("title") or "",
                source=(a.get("source") or {}).get("name", ""),
                published=published,
                url=a.get("url") or "",
                summary=a.get("description") or "",
            ))
        return articles


# ---------------------------------------------------------------------------
# Main aggregator
# ---------------------------------------------------------------------------

class NewsAggregator:
    """Multi-source news aggregator with caching and deduplication.

    By default uses Google News RSS (no API key).  If ``NEWSAPI_KEY``
    is set in the environment, also queries NewsAPI for richer data.

    Parameters
    ----------
    cache_ttl_sec : int
        How long cached results stay valid (default 300 = 5 min).
    use_newsapi : bool
        If *True* and a key is available, also query NewsAPI.
    """

    def __init__(self, cache_ttl_sec: int = 300, use_newsapi: bool = True):
        self._google = GoogleNewsSource()
        self._newsapi = NewsAPISource()
        self._use_newsapi = use_newsapi and self._newsapi.available
        self._cache: Dict[str, tuple] = {}
        self._cache_ttl = cache_ttl_sec

        sources = ["Google News RSS"]
        if self._use_newsapi:
            sources.append("NewsAPI")
        logger.info("NewsAggregator sources: %s", sources)

    # ---- cache ----

    def _cache_get(self, key: str):
        if key in self._cache:
            ts, data = self._cache[key]
            if time.time() - ts < self._cache_ttl:
                return data
        return None

    def _cache_set(self, key: str, data):
        self._cache[key] = (time.time(), data)

    def clear_cache(self):
        self._cache.clear()

    # ---- public API ----

    def fetch_news(
        self,
        query: str,
        days_back: int = 7,
        max_results: int = 20,
    ) -> List[dict]:
        """Fetch news articles matching *query* from all active sources.

        Results are deduplicated by title similarity and sorted by date
        (most recent first).
        """
        cache_key = f"search:{query}:{days_back}:{max_results}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        articles: List[dict] = []

        # Google News (always available)
        articles.extend(
            self._google.search(query, days_back=days_back, max_results=max_results)
        )

        # NewsAPI (if enabled)
        if self._use_newsapi:
            articles.extend(
                self._newsapi.search(query, days_back=days_back, max_results=max_results)
            )

        articles = self._deduplicate(articles)
        articles.sort(key=lambda a: a["published"], reverse=True)
        articles = articles[:max_results]

        self._cache_set(cache_key, articles)
        return articles

    def fetch_news_for_topic(
        self,
        topic: str,
        max_results: int = 20,
    ) -> List[dict]:
        """Fetch news for a broad topic category.

        Supported topics: WORLD, NATION, BUSINESS, TECHNOLOGY,
        ENTERTAINMENT, SPORTS, SCIENCE, HEALTH.
        """
        cache_key = f"topic:{topic}:{max_results}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        articles = self._google.topic(topic, max_results=max_results)
        articles.sort(key=lambda a: a["published"], reverse=True)

        self._cache_set(cache_key, articles)
        return articles

    def get_trending_headlines(self, max_results: int = 20) -> List[dict]:
        """Get current top/trending headlines."""
        cache_key = f"trending:{max_results}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        articles: List[dict] = []
        articles.extend(self._google.trending(max_results=max_results))
        if self._use_newsapi:
            articles.extend(self._newsapi.trending(max_results=max_results))

        articles = self._deduplicate(articles)
        articles.sort(key=lambda a: a["published"], reverse=True)
        articles = articles[:max_results]

        self._cache_set(cache_key, articles)
        return articles

    @property
    def sources(self) -> List[str]:
        """List of active news source names."""
        s = ["Google News RSS"]
        if self._use_newsapi:
            s.append("NewsAPI")
        return s

    # ---- dedup ----

    @staticmethod
    def _deduplicate(articles: List[dict]) -> List[dict]:
        """Remove near-duplicate articles based on title similarity."""
        seen: set = set()
        unique: List[dict] = []
        for a in articles:
            # Normalize title for comparison
            norm = re.sub(r"[^a-z0-9 ]", "", a["title"].lower()).strip()
            # Use first 60 chars as a fingerprint
            fp = norm[:60]
            if fp not in seen:
                seen.add(fp)
                unique.append(a)
        return unique

    # ---- repr ----

    def __repr__(self) -> str:
        return f"<NewsAggregator sources={self.sources}>"


# ---------------------------------------------------------------------------
# Utility: format articles for display
# ---------------------------------------------------------------------------

def format_articles(articles: List[dict], max_display: int = 10) -> str:
    """Pretty-print a list of articles."""
    lines = []
    for i, a in enumerate(articles[:max_display], 1):
        age = ""
        if a.get("published"):
            delta = datetime.datetime.now(datetime.timezone.utc) - a["published"]
            if delta.days > 0:
                age = f"{delta.days}d ago"
            else:
                hours = delta.seconds // 3600
                age = f"{hours}h ago"
        source = f"[{a['source']}]" if a["source"] else ""
        lines.append(f"  {i:>2}. {source:20s} {a['title'][:70]}")
        if age:
            lines[-1] += f"  ({age})"
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Quick smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    )

    print("=" * 60)
    print("News Aggregator — Quick Smoke Test")
    print("=" * 60)

    agg = NewsAggregator()
    print(f"\n{agg}")
    print(f"Active sources: {agg.sources}")

    print("\n--- Trending Headlines ---")
    trending = agg.get_trending_headlines(max_results=5)
    print(format_articles(trending))

    print("\n--- Search: 'federal reserve interest rate' ---")
    fed = agg.fetch_news("federal reserve interest rate", days_back=7, max_results=5)
    print(format_articles(fed))

    print("\n--- Topic: BUSINESS ---")
    biz = agg.fetch_news_for_topic("BUSINESS", max_results=5)
    print(format_articles(biz))

    print(f"\n✓ Smoke test complete")
