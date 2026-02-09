"""
Sentiment Analyzer — Experiment 2.2
====================================
Multi-method sentiment scoring for news articles related to Kalshi
prediction markets.  Uses up to three backends — VADER, TextBlob, and
a HuggingFace transformer — with graceful degradation when a library
is unavailable.

Scoring
-------
Each backend produces a polarity score in the range ``[-1, +1]``.  An
ensemble score is computed as a weighted average of available methods,
then mapped to a human-readable label:

    =============================  ==========
    Score range                    Label
    =============================  ==========
    score <= -0.4                  very_negative
    -0.4 < score <= -0.1          negative
    -0.1 < score < 0.1            neutral
    0.1 <= score < 0.4            positive
    score >= 0.4                  very_positive
    =============================  ==========

Caching
-------
Text analysis results are cached in-memory using an MD5 hash of the
first 500 characters as the key, with a configurable TTL (default
10 minutes).
"""

import hashlib
import logging
import time
from typing import Dict, List, Optional

logger = logging.getLogger("sentiment_analyzer")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

NEUTRAL_THRESHOLD = 0.1
ENSEMBLE_WEIGHTS = {"vader": 0.35, "textblob": 0.25, "huggingface": 0.40}

# ---------------------------------------------------------------------------
# Lazy loaders — graceful degradation
# ---------------------------------------------------------------------------

_vader_analyzer = None
_textblob_available: Optional[bool] = None
_hf_pipeline = None


def _load_vader():
    """Load NLTK VADER sentiment analyzer.  Downloads lexicon if needed."""
    global _vader_analyzer
    if _vader_analyzer is not None:
        return _vader_analyzer
    try:
        import nltk
        try:
            from nltk.sentiment.vader import SentimentIntensityAnalyzer
            _vader_analyzer = SentimentIntensityAnalyzer()
        except LookupError:
            nltk.download("vader_lexicon", quiet=True)
            from nltk.sentiment.vader import SentimentIntensityAnalyzer
            _vader_analyzer = SentimentIntensityAnalyzer()
        logger.info("VADER sentiment analyzer loaded")
        return _vader_analyzer
    except ImportError:
        logger.info("nltk not installed — VADER unavailable")
    except Exception as exc:
        logger.warning("Failed to load VADER: %s", exc)
    return None


def _load_textblob() -> bool:
    """Check whether TextBlob is importable."""
    global _textblob_available
    if _textblob_available is not None:
        return _textblob_available
    try:
        from textblob import TextBlob  # noqa: F401
        _textblob_available = True
        logger.info("TextBlob loaded")
    except ImportError:
        _textblob_available = False
        logger.info("textblob not installed — TextBlob unavailable")
    return _textblob_available


def _load_hf_pipeline():
    """Load the HuggingFace sentiment-analysis pipeline."""
    global _hf_pipeline
    if _hf_pipeline is not None:
        return _hf_pipeline
    try:
        from transformers import pipeline
        _hf_pipeline = pipeline(
            "sentiment-analysis",
            model="distilbert-base-uncased-finetuned-sst-2-english",
            truncation=True,
            max_length=512,
        )
        logger.info("HuggingFace sentiment pipeline loaded")
        return _hf_pipeline
    except ImportError:
        logger.info("transformers not installed — HuggingFace unavailable")
    except Exception as exc:
        logger.warning("Failed to load HuggingFace pipeline: %s", exc)
    return None


# ---------------------------------------------------------------------------
# Main class
# ---------------------------------------------------------------------------

class SentimentAnalyzer:
    """Multi-method sentiment analyzer with ensemble scoring.

    Parameters
    ----------
    use_vader : bool
        Enable VADER backend (default True).
    use_textblob : bool
        Enable TextBlob backend (default True).
    use_huggingface : bool
        Enable HuggingFace transformer backend (default True).
    cache_ttl_sec : int
        Cache lifetime in seconds (default 600 = 10 min).
    """

    def __init__(
        self,
        use_vader: bool = True,
        use_textblob: bool = True,
        use_huggingface: bool = True,
        cache_ttl_sec: int = 600,
    ):
        self._methods: Dict[str, bool] = {}

        if use_vader:
            self._methods["vader"] = _load_vader() is not None
        if use_textblob:
            self._methods["textblob"] = _load_textblob()
        if use_huggingface:
            self._methods["huggingface"] = _load_hf_pipeline() is not None

        available = [m for m, ok in self._methods.items() if ok]
        if not available:
            logger.warning("No sentiment backends available — scores will be 0")
        else:
            logger.info("Sentiment backends: %s", available)

        self._cache: Dict[str, tuple] = {}
        self._cache_ttl = cache_ttl_sec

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
        """Clear the in-memory cache."""
        self._cache.clear()

    # ---- individual scorers ----

    def _score_vader(self, text: str) -> Optional[Dict]:
        """Score text using VADER.

        Returns
        -------
        dict or None
            ``{method, score, details}`` where score is the VADER
            compound score in [-1, 1].
        """
        analyzer = _load_vader()
        if analyzer is None:
            return None
        try:
            scores = analyzer.polarity_scores(text)
            return {
                "method": "vader",
                "score": scores["compound"],
                "details": {
                    "positive": scores["pos"],
                    "negative": scores["neg"],
                    "neutral": scores["neu"],
                },
            }
        except Exception as exc:
            logger.warning("VADER scoring failed: %s", exc)
            return None

    def _score_textblob(self, text: str) -> Optional[Dict]:
        """Score text using TextBlob polarity.

        Returns
        -------
        dict or None
            ``{method, score, details}`` where score is TextBlob
            polarity in [-1, 1].
        """
        if not _load_textblob():
            return None
        try:
            from textblob import TextBlob
            blob = TextBlob(text)
            return {
                "method": "textblob",
                "score": blob.sentiment.polarity,
                "details": {
                    "polarity": blob.sentiment.polarity,
                    "subjectivity": blob.sentiment.subjectivity,
                },
            }
        except Exception as exc:
            logger.warning("TextBlob scoring failed: %s", exc)
            return None

    def _score_huggingface(self, text: str) -> Optional[Dict]:
        """Score text using the HuggingFace sentiment pipeline.

        Converts the POSITIVE/NEGATIVE label + confidence to a
        score in [-1, 1].

        Returns
        -------
        dict or None
            ``{method, score, details}``.
        """
        pipe = _load_hf_pipeline()
        if pipe is None:
            return None
        try:
            # Truncate to avoid transformer length issues
            result = pipe(text[:512])[0]
            label = result["label"]
            confidence = result["score"]
            score = confidence if label == "POSITIVE" else -confidence
            return {
                "method": "huggingface",
                "score": score,
                "details": {
                    "label": label,
                    "confidence": confidence,
                },
            }
        except Exception as exc:
            logger.warning("HuggingFace scoring failed: %s", exc)
            return None

    # ---- ensemble ----

    def _ensemble_score(self, methods_results: List[Dict]) -> float:
        """Compute a weighted average from available method results.

        Re-normalizes weights so they sum to 1.0 using only the
        methods that returned a result.

        Parameters
        ----------
        methods_results : list of dict
            Each dict has ``method`` and ``score`` keys.

        Returns
        -------
        float
            Ensemble score in [-1, 1].
        """
        if not methods_results:
            return 0.0

        total_weight = 0.0
        weighted_sum = 0.0
        for r in methods_results:
            w = ENSEMBLE_WEIGHTS.get(r["method"], 0.25)
            weighted_sum += r["score"] * w
            total_weight += w

        if total_weight == 0:
            return 0.0
        return round(weighted_sum / total_weight, 4)

    # ---- core analysis ----

    def analyze_text(self, text: str) -> Dict:
        """Analyze the sentiment of a text string.

        Parameters
        ----------
        text : str
            The text to analyze.

        Returns
        -------
        dict
            Keys: ``score`` (float -1..1), ``label`` (str),
            ``confidence`` (float 0..1), ``methods`` (list of dicts).
        """
        if not text or not text.strip():
            return {
                "score": 0.0,
                "label": "neutral",
                "confidence": 0.0,
                "methods": [],
            }

        # Check cache
        cache_key = hashlib.md5(text[:500].encode()).hexdigest()
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        # Run each enabled method
        methods_results: List[Dict] = []

        if self._methods.get("vader"):
            r = self._score_vader(text)
            if r is not None:
                methods_results.append(r)

        if self._methods.get("textblob"):
            r = self._score_textblob(text)
            if r is not None:
                methods_results.append(r)

        if self._methods.get("huggingface"):
            r = self._score_huggingface(text)
            if r is not None:
                methods_results.append(r)

        score = self._ensemble_score(methods_results)
        label = self.get_sentiment_label(score)
        confidence = self.calculate_confidence(methods_results)

        result = {
            "score": score,
            "label": label,
            "confidence": confidence,
            "methods": methods_results,
        }

        self._cache_set(cache_key, result)
        return result

    def analyze_article(self, article: Dict) -> Dict:
        """Analyze sentiment of a news article dict.

        Concatenates the article's title and summary for analysis,
        then augments the result with article metadata.

        Parameters
        ----------
        article : dict
            A NewsArticle dict with ``title`` and optional ``summary``.

        Returns
        -------
        dict
            The article dict with an added ``sentiment`` key.
        """
        title = article.get("title", "")
        summary = article.get("summary", "")
        text = f"{title}. {summary}".strip(". ")

        sentiment = self.analyze_text(text)

        result = dict(article)
        result["sentiment"] = sentiment
        return result

    def batch_analyze(self, articles: List[Dict]) -> List[Dict]:
        """Add sentiment analysis to a list of articles.

        Parameters
        ----------
        articles : list of dict
            NewsArticle dicts.

        Returns
        -------
        list of dict
            Each article dict augmented with a ``sentiment`` key.
        """
        return [self.analyze_article(a) for a in articles]

    # ---- static helpers ----

    @staticmethod
    def get_sentiment_label(score: float) -> str:
        """Map a numeric score to a human-readable label.

        Parameters
        ----------
        score : float
            Sentiment score in [-1, 1].

        Returns
        -------
        str
            One of: very_negative, negative, neutral, positive,
            very_positive.
        """
        if score <= -0.4:
            return "very_negative"
        elif score <= -NEUTRAL_THRESHOLD:
            return "negative"
        elif score < NEUTRAL_THRESHOLD:
            return "neutral"
        elif score < 0.4:
            return "positive"
        else:
            return "very_positive"

    @staticmethod
    def calculate_confidence(methods_results: List[Dict]) -> float:
        """Estimate confidence based on method agreement and count.

        Factors:
        - More methods → higher base confidence
        - Greater agreement (lower std dev of scores) → higher confidence
        - Larger magnitude → higher confidence

        Parameters
        ----------
        methods_results : list of dict
            Each dict has ``method`` and ``score`` keys.

        Returns
        -------
        float
            Confidence score between 0.0 and 1.0.
        """
        if not methods_results:
            return 0.0

        scores = [r["score"] for r in methods_results]
        n = len(scores)

        # Base confidence from number of methods
        method_factor = min(n / 3.0, 1.0)

        # Agreement factor: 1.0 when all methods agree, lower when they diverge
        if n >= 2:
            mean = sum(scores) / n
            variance = sum((s - mean) ** 2 for s in scores) / n
            std_dev = variance ** 0.5
            agreement_factor = max(0.0, 1.0 - std_dev)
        else:
            agreement_factor = 0.7  # single method — moderate confidence

        # Magnitude factor: stronger signals are more confident
        avg_magnitude = sum(abs(s) for s in scores) / n
        magnitude_factor = min(avg_magnitude * 2, 1.0)

        confidence = (
            0.4 * method_factor
            + 0.35 * agreement_factor
            + 0.25 * magnitude_factor
        )
        return round(min(confidence, 1.0), 3)

    # ---- summary ----

    def summarize_sentiments(self, analyzed_articles: List[Dict]) -> Dict:
        """Compute aggregate sentiment statistics.

        Parameters
        ----------
        analyzed_articles : list of dict
            Articles with a ``sentiment`` key (output of batch_analyze).

        Returns
        -------
        dict
            Keys: article_count, avg_score, avg_label,
            label_distribution, most_positive, most_negative.
        """
        if not analyzed_articles:
            return {
                "article_count": 0,
                "avg_score": 0.0,
                "avg_label": "neutral",
                "label_distribution": {},
                "most_positive": None,
                "most_negative": None,
            }

        scores = []
        labels: Dict[str, int] = {}
        best, worst = None, None
        best_score, worst_score = -2.0, 2.0

        for a in analyzed_articles:
            s = a.get("sentiment", {})
            sc = s.get("score", 0.0)
            lb = s.get("label", "neutral")
            scores.append(sc)
            labels[lb] = labels.get(lb, 0) + 1

            if sc > best_score:
                best_score = sc
                best = a
            if sc < worst_score:
                worst_score = sc
                worst = a

        avg = sum(scores) / len(scores)
        return {
            "article_count": len(analyzed_articles),
            "avg_score": round(avg, 4),
            "avg_label": self.get_sentiment_label(avg),
            "label_distribution": labels,
            "most_positive": {
                "title": best.get("title", "")[:80],
                "score": best_score,
            } if best else None,
            "most_negative": {
                "title": worst.get("title", "")[:80],
                "score": worst_score,
            } if worst else None,
        }

    # ---- repr ----

    def __repr__(self) -> str:
        available = [m for m, ok in self._methods.items() if ok]
        return f"<SentimentAnalyzer methods={available}>"


# ---------------------------------------------------------------------------
# Quick smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
    )

    print("=" * 60)
    print("Sentiment Analyzer — Quick Smoke Test")
    print("=" * 60)

    sa = SentimentAnalyzer()
    print(f"\n{sa}")

    test_texts = [
        ("Positive", "Markets surge as economy shows strong growth and record employment numbers"),
        ("Negative", "Stock market crashes amid fears of recession and rising unemployment"),
        ("Neutral", "The Federal Reserve held its scheduled meeting on Wednesday afternoon"),
    ]

    for label, text in test_texts:
        result = sa.analyze_text(text)
        print(f"\n  [{label}] \"{text[:60]}…\"")
        print(f"    Score: {result['score']:+.4f}  Label: {result['label']}")
        print(f"    Confidence: {result['confidence']:.3f}")
        for m in result["methods"]:
            print(f"      {m['method']:12s}: {m['score']:+.4f}")

    print("\n✓ Smoke test complete")
