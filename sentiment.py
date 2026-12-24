"""MODEL: score how positive or negative a piece of text is.

This file is the only place that knows which scoring method is used. To try a
different one later (for example FinBERT), only score_headline changes.
"""

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

# Created once when the file loads, then reused for every headline.
analyzer = SentimentIntensityAnalyzer()


def score_headline(text):
    """Return a score from -1 (very negative) to +1 (very positive).

    VADER is a rule-based scorer: it looks words up in a dictionary of
    positive and negative words and combines them into one "compound" number.
    """
    return analyzer.polarity_scores(text)["compound"]
