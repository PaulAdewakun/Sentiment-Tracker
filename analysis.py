"""MODEL: turn prices and scored headlines into daily sentiment and lag correlations.

Every function here is "pure": data goes in, data comes out. There is no
database, no internet and no screen code in this file.

The research question: does sentiment lead price, follow it, or neither?
    - "Sentiment leads price": does today's sentiment line up with the price
      move over the NEXT 1, 3 or 5 trading days?
    - "Price leads sentiment": does today's sentiment line up with the price
      move over the PREVIOUS 1, 3 or 5 trading days?
"""

import math
from bisect import bisect_left
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

LAGS = [1, 3, 5]          # how many trading days ahead / behind to compare
MIN_PAIRS = 10            # don't report a correlation built on fewer days than this

NEW_YORK = ZoneInfo("America/New_York")
MARKET_CLOSE_HOUR = 16    # the US market closes at 4 pm New York time

SENTIMENT_LEADS = "Sentiment leads price"
PRICE_LEADS = "Price leads sentiment"


# --- Prices -----------------------------------------------------------------

def price_table(price_rows):
    """Build a table of adjusted closes plus the 1/3/5-day moves around each day.

    price_rows is a list of (date_text, adjusted_close) pairs, oldest first.
    forward_3d is the % move from today's close to the close 3 trading days later.
    past_3d is the % move from the close 3 trading days ago to today's close.
    """
    prices = pd.DataFrame(price_rows, columns=["date", "adjusted_close"])
    prices["date"] = pd.to_datetime(prices["date"])
    prices = prices.set_index("date")

    for lag in LAGS:
        later_close = prices["adjusted_close"].shift(-lag)   # the close `lag` rows ahead
        earlier_close = prices["adjusted_close"].shift(lag)  # the close `lag` rows back
        prices[f"forward_{lag}d"] = later_close / prices["adjusted_close"] - 1
        prices[f"past_{lag}d"] = prices["adjusted_close"] / earlier_close - 1

    return prices


# --- Sentiment --------------------------------------------------------------

def trading_day_for(published_at, trading_days):
    """Which trading day should an article count towards?

    published_at is UTC text like "2026-01-05 15:00:00". trading_days is a
    sorted list of "YYYY-MM-DD" text. Rules:
      - Published before the 4 pm New York close: counts for that day.
      - Published after the close: the market can only react the next day.
      - Weekends and holidays roll forward to the next trading day.
    Returns None if the article is newer than the last trading day we have.
    """
    utc_time = datetime.strptime(published_at, "%Y-%m-%d %H:%M:%S")
    utc_time = utc_time.replace(tzinfo=timezone.utc)
    new_york_time = utc_time.astimezone(NEW_YORK)

    day = new_york_time.date()
    if new_york_time.hour >= MARKET_CLOSE_HOUR:
        day = day + timedelta(days=1)

    # bisect_left finds the first trading day that is on or after `day`.
    position = bisect_left(trading_days, day.isoformat())
    if position == len(trading_days):
        return None
    return trading_days[position]


def daily_sentiment(article_pairs, trading_days):
    """Average the headline scores for each trading day.

    article_pairs is a list of (published_at, sentiment) pairs.
    Returns a table with one row per day that had news: the average
    sentiment and the number of articles.
    """
    rows = []
    for published_at, sentiment in article_pairs:
        day = trading_day_for(published_at, trading_days)
        if day is not None:
            rows.append((day, sentiment))

    if not rows:
        return pd.DataFrame({"sentiment": [], "articles": []}, index=pd.DatetimeIndex([]))

    scores = pd.DataFrame(rows, columns=["date", "sentiment"])
    grouped = scores.groupby("date")["sentiment"]
    daily = pd.DataFrame({"sentiment": grouped.mean(), "articles": grouped.count()})
    daily.index = pd.to_datetime(daily.index)
    return daily


# --- Lag correlations -------------------------------------------------------

def lag_correlations(prices, sentiment, lags=LAGS):
    """Measure how daily sentiment lines up with price moves.

    Only days that have both a price and at least one article are used. Days
    without news are left out, not counted as zero.

    Returns a list of dictionaries, one per direction and lag, each holding:
    direction, lag, correlation (None if too few days), pairs (days used), and
    beyond_chance (a rough test that the result is bigger than luck would give).
    """
    joined = prices.join(sentiment, how="inner")
    results = []

    for lag in lags:
        comparisons = [
            (SENTIMENT_LEADS, f"forward_{lag}d"),
            (PRICE_LEADS, f"past_{lag}d"),
        ]
        for direction, column in comparisons:
            both = joined[["sentiment", column]].dropna()
            pairs = len(both)

            correlation = None
            if pairs >= MIN_PAIRS:
                correlation = float(both["sentiment"].corr(both[column]))
                if math.isnan(correlation):
                    correlation = None

            beyond_chance = False
            if correlation is not None:
                # Rule of thumb: |r| above 2/sqrt(n) is unlikely to be luck.
                # Overlapping 3- and 5-day windows share days, so each day
                # counts for less: dividing n by the lag makes the test stricter.
                beyond_chance = abs(correlation) > 2 / math.sqrt(pairs / lag)

            results.append({
                "direction": direction,
                "lag": lag,
                "correlation": correlation,
                "pairs": pairs,
                "beyond_chance": beyond_chance,
            })

    return results
