# Experiment 2.2 — Sentiment Analysis & Price Correlation

## Objective

Add sentiment analysis to determine whether news about a Kalshi market
is bullish or bearish, and correlate sentiment with actual price
movements to assess predictive value.

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                       SentimentCorrelator                            │
│                                                                      │
│  correlate_sentiment_with_price()  → correlation stats               │
│  analyze_sentiment_lead_time()     → lead-time analysis              │
│  get_market_sentiment_summary()    → quick snapshot                   │
│  identify_high_correlation_markets() → multi-market screen           │
│                                                                      │
│  ┌────────────────────┐  ┌───────────────────────────────────────┐   │
│  │ SentimentAnalyzer   │  │  MarketNewsMapper (Exp 2.1)           │   │
│  │                     │  │  HistoricalDataClient (Exp 1.3)       │   │
│  │  VADER (nltk)       │  │  MarketDataClient (Exp 1.2)           │   │
│  │  TextBlob           │  │  NewsAggregator (Exp 2.1)             │   │
│  │  HuggingFace        │  │                                       │   │
│  │  (DistilBERT)       │  │  Fetches news, extracts keywords,     │   │
│  │                     │  │  retrieves prices, aligns timestamps  │   │
│  │  Ensemble scoring   │  │                                       │   │
│  └────────────────────┘  └───────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────────┘
```

## Sentiment Methods

| Method | Library | Speed | Strengths | Score Range |
|--------|---------|-------|-----------|-------------|
| VADER | `nltk` | Fast | Social media / news text, handles slang and punctuation emphasis | -1 to +1 (compound) |
| TextBlob | `textblob` | Fast | General polarity, also provides subjectivity | -1 to +1 (polarity) |
| HuggingFace | `transformers` | Slower | Deep contextual understanding via DistilBERT fine-tuned on SST-2 | -1 to +1 (derived from POSITIVE/NEGATIVE + confidence) |

**Ensemble weights:** VADER 35%, TextBlob 25%, HuggingFace 40%.
Weights are re-normalized when a method is unavailable.

## Correlation Approach

1. **Fetch news** for a market using MarketNewsMapper
2. **Score sentiment** for each article using the ensemble analyzer
3. **Retrieve price history** (candlesticks) from the Kalshi API
4. **Align timestamps** — for each article, find the first price candle
   after the article's publish time
5. **Pair data** — create (sentiment_score, price_change_pct) tuples
6. **Compute statistics:**
   - **Pearson correlation** — linear relationship strength
   - **Spearman correlation** — monotonic relationship strength
   - **Directional accuracy** — % of times sentiment direction matches
     price direction

**Lead-time analysis** shifts article timestamps forward (e.g. +6h,
+24h) to test whether sentiment *predicts* future price movements.

## Files

| File | Purpose |
|------|---------|
| `src/sentiment_analyzer.py` | Multi-method sentiment scoring with ensemble + caching |
| `src/sentiment_correlator.py` | Sentiment-price correlation, lead-time analysis, market screening |
| `tests/test_sentiment_analysis.py` | 8-test validation suite |
| `notebooks/experiment_2.2_demo.ipynb` | Interactive notebook with scatter plots and bar charts |
| `docs/EXPERIMENT_2.2_SUMMARY.md` | This document |

## Test Suite

| # | Test | Validates |
|---|------|-----------|
| 1 | Positive sentiment | Known positive texts score > 0.1 |
| 2 | Negative sentiment | Known negative texts score < -0.1 |
| 3 | Neutral sentiment | Factual texts score near zero |
| 4 | Article analysis | Article dict returns correct keys |
| 5 | Batch analysis | Multiple articles each get `sentiment` key |
| 6 | Ensemble scoring | Multiple methods loaded and producing scores |
| 7 | Sentiment labels | Boundary values map to correct labels |
| 8 | Market sentiment summary | End-to-end with real market data |

## Running

```bash
# Install dependencies
pip install nltk textblob transformers torch scipy

# Quick smoke tests
python -m src.sentiment_analyzer
python -m src.sentiment_correlator

# Full test suite
python tests/test_sentiment_analysis.py

# Interactive notebook
cd notebooks && jupyter notebook experiment_2.2_demo.ipynb
```

## Key Findings

### What Works
- Ensemble scoring produces more robust results than any single method
- VADER is excellent for headline-style text and requires no model download
- HuggingFace provides the most nuanced analysis for ambiguous text
- Graceful degradation ensures the system works even if some libraries
  are missing
- Caching prevents redundant analysis of the same text

### Limitations
- **Short article titles** from Google News RSS limit sentiment signal
  quality — full article text would improve accuracy
- **Prediction market prices are bounded** (0–1), which limits price
  variance and makes correlation harder to detect
- **Small sample sizes** in short time windows reduce statistical power
  — at least 3 data pairs are needed for correlation
- **Efficient markets** — prediction market prices may already reflect
  public news sentiment, reducing observable correlation
- **Domain specificity** — general sentiment models may miss
  prediction-market-specific nuances (e.g. "close above 5000" is not
  positive or negative in general, but has clear meaning for the market)

### Recommendations
1. Use sentiment as one signal among many — don't trade on sentiment alone
2. Markets with high correlation + high directional accuracy are the
   best candidates for sentiment-based trading
3. Lead-time analysis can identify optimal entry timing
4. Adding NewsAPI (for article summaries) would significantly improve
   sentiment signal quality
5. Future: fine-tune a sentiment model on prediction-market-specific text
