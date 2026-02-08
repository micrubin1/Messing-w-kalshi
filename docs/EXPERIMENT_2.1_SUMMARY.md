# Experiment 2.1 — News-to-Market Mapping

## Objective

Build a system that fetches news articles and maps them to specific Kalshi
prediction markets, enabling the agentic advisor to incorporate current
events into its trading decisions.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     MarketNewsMapper                             │
│                                                                 │
│  extract_market_keywords()  →  search query                     │
│  find_relevant_news()       →  scored articles                  │
│  map_news_to_markets()      →  bulk mapping                     │
│  format_dashboard()         →  readable display                 │
│  analyze_coverage()         →  coverage statistics              │
│                                                                 │
│  ┌──────────────────────┐   ┌────────────────────────────────┐  │
│  │   NewsAggregator     │   │   MarketDataClient (Exp 1.2)   │  │
│  │                      │   │                                │  │
│  │  Google News RSS     │   │  Market titles, tickers,       │  │
│  │  (no API key)        │   │  event data                    │  │
│  │                      │   │                                │  │
│  │  NewsAPI (optional)  │   └────────────────────────────────┘  │
│  └──────────────────────┘                                       │
└─────────────────────────────────────────────────────────────────┘
```

## News Sources

| Source | API Key | Coverage | Metadata |
|--------|---------|----------|----------|
| Google News RSS | Not needed | Good — broad headline coverage | Title, source, date, link |
| NewsAPI (optional) | Free at newsapi.org | Rich — 30-day history, 80k+ sources | Title, source, date, link, summary |

## Mapping Pipeline

1. **Keyword extraction** — Parse market title to identify entities
   (people, companies, events) and domain terms. Known multi-word
   entities (e.g. "Federal Reserve", "S&P 500") are preserved as units.

2. **News search** — Query the aggregator using the extracted keywords.
   Caches results to avoid redundant requests.

3. **Relevance scoring** (0.0–1.0) — Three components:
   - Keyword overlap (up to 0.60): fraction of market keywords in article
   - Recency (up to 0.25): articles < 6h score highest
   - Source quality (up to 0.15): major outlets get a small boost

4. **Filter and rank** — Articles below the minimum relevance threshold
   (default 0.15) are dropped; remainder sorted by score.

## Files

| File | Purpose |
|------|---------|
| `news_aggregator.py` | NewsAggregator — multi-source fetcher with caching/dedup |
| `market_news_mapper.py` | MarketNewsMapper — keyword extraction, scoring, dashboards |
| `test_news_mapping.py` | 7-test validation suite |
| `experiment_2.1_demo.ipynb` | Interactive notebook with dashboards and coverage charts |
| `EXPERIMENT_2.1_SUMMARY.md` | This document |

## Test Suite

| # | Test | Validates |
|---|------|-----------|
| 1 | News fetching | Trending + keyword search return articles |
| 2 | Topic fetching | BUSINESS, SPORTS, SCIENCE topic sections |
| 3 | Keyword extraction | Entities extracted from market-style titles |
| 4 | Relevance scoring | Relevant articles outscore irrelevant ones |
| 5 | Market-news mapping | End-to-end mapping for diverse markets |
| 6 | Dashboard display | Formatted market + news view |
| 7 | Coverage analysis | Statistics across a market sample |

## Running

```bash
# Run test suite
python test_news_mapping.py

# Quick smoke tests
python news_aggregator.py
python market_news_mapper.py

# Interactive notebook
jupyter notebook experiment_2.1_demo.ipynb
```

## Key Findings

### What Works
- Google News RSS provides immediate, zero-setup news access
- Keyword extraction handles most market title patterns correctly
- Relevance scoring produces intuitive results — articles about the
  market's topic score high, unrelated articles score low
- Politics, economics, and crypto markets have excellent coverage

### Limitations
- **No article summaries** from Google News RSS — only title + source
- **Niche markets** (obscure sports matchups, hyper-specific events)
  may not have matching news articles
- **Simple keyword matching** can miss semantic relationships
  (e.g. "inflation" relates to "Fed rate decision")
- **Rate limiting** — Google News RSS should be queried at ≤ 1 req/sec

### Recommendations for Agent
1. Use news coverage as a signal — markets with more news may be
   more predictable (more public information available)
2. Add a NewsAPI key for richer data (summaries enable better scoring)
3. Future enhancement: use an LLM to assess relevance and extract
   sentiment from article content
4. Markets with zero news coverage may be harder to trade — flag them
