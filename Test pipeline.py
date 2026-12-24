import os
from datetime import date, datetime, timezone

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import controller
from analysis import (
    PRICE_LEADS,
    SENTIMENT_LEADS,
    daily_sentiment,
    lag_correlations,
    plain_english_summary,
    price_table,
    trading_day_for,
)
from db import connect, query, upsert_many
from news import (
    NEWS_COLUMNS,
    NEWS_TABLE,
    articles_to_rows,
    date_windows,
    ingest_news,
)
from prices import PRICE_COLUMNS, PRICE_TABLE
from sentiment import score_headline

# Tests that use the controller point it at a temporary database, so they can
# never touch your real financialData.db.


# --- Fake data helpers -------------------------------------------------------

def make_trading_days(count=60):
    """Weekdays starting Monday 2026-01-05, as "YYYY-MM-DD" text."""
    days = pd.bdate_range("2026-01-05", periods=count)
    return [day.strftime("%Y-%m-%d") for day in days]


def make_sentiments(count=60):
    """A repeatable, varied list of sentiment scores between -1 and +1."""
    scores = []
    for i in range(count):
        scores.append(((i * 37) % 21 - 10) / 10)
    return scores




























def fake_news_fetcher(ticker, start, end, api_key):
    """Stands in for Finnhub: one article per week, with an id built from the date."""
    if start == "2026-01-08":
        raise ValueError("simulated failure")
    published = datetime.strptime(start + " 15:00:00", "%Y-%m-%d %H:%M:%S")
    published = published.replace(tzinfo=timezone.utc)
    return [{
        "id": int(start.replace("-", "")),
        "datetime": int(published.timestamp()),
        "headline": "Record profits, great results",
        "summary": "",
        "source": "FakeWire",
        "url": "",
    }]


def bad_key_fetcher(ticker, start, end, api_key):
    raise PermissionError("bad key")


def saved_article_ids(conn):
    rows = query(conn, "SELECT article_id FROM news_articles ORDER BY article_id")
    ids = []
    for row in rows:
        ids.append(row[0])
    return ids


# --- Sentiment ---------------------------------------------------------------

def test_positive_and_negative_headlines_score_correctly():
    assert score_headline("Exxon reports record profit, great quarter") > 0.3
    assert score_headline("Refinery fire causes terrible losses") < -0.3


# --- News --------------------------------------------------------------------

def test_date_windows_cover_the_range_without_gaps():
    windows = date_windows(date(2026, 1, 1), date(2026, 1, 20))
    assert windows == [
        ("2026-01-01", "2026-01-07"),
        ("2026-01-08", "2026-01-14"),
        ("2026-01-15", "2026-01-20"),
    ]


def test_articles_to_rows_converts_scores_and_skips_incomplete():
    published = datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc)
    articles = [
        {"id": 1, "datetime": int(published.timestamp()), "headline": "Great news, record profit",
         "summary": "s", "source": "Wire", "url": "u"},
        {"id": 2, "datetime": int(published.timestamp()), "headline": ""},  # no headline
        {"datetime": int(published.timestamp()), "headline": "No id"},      # no id
    ]
    rows = articles_to_rows("XOM", articles)
    assert len(rows) == 1
    assert len(rows[0]) == len(NEWS_COLUMNS)
    assert rows[0][:3] == ("XOM", 1, "2026-01-05 15:00:00")
    assert rows[0][7] > 0  # the headline is positive


def test_ingest_news_saves_articles_and_skips_failed_weeks():
    conn = connect(":memory:")
    stored = ingest_news(
        conn, ["XOM"], "key", fetcher=fake_news_fetcher,
        pause_seconds=0, days_back=14, today=date(2026, 1, 15),
    )
    # Three weekly requests (Jan 1, 8 and 15). The Jan 8 week fails and is skipped.
    assert stored == {"XOM": 2}
    assert saved_article_ids(conn) == [20260101, 20260115]


def test_ingest_news_continues_from_the_newest_saved_article():
    conn = connect(":memory:")
    ingest_news(conn, ["XOM"], "key", fetcher=fake_news_fetcher,
                pause_seconds=0, days_back=14, today=date(2026, 1, 15))
    # Newest saved article is from Jan 15, so the next run starts at Jan 14.
    ingest_news(conn, ["XOM"], "key", fetcher=fake_news_fetcher,
                pause_seconds=0, days_back=14, today=date(2026, 1, 22))
    assert saved_article_ids(conn) == [20260101, 20260114, 20260115, 20260121]


def test_bad_api_key_stops_the_whole_download():
    conn = connect(":memory:")
    with pytest.raises(PermissionError):
        ingest_news(conn, ["XOM", "SU"], "key", fetcher=bad_key_fetcher,
                    pause_seconds=0, today=date(2026, 1, 15))


# --- Analysis ----------------------------------------------------------------

TRADING_DAYS = ["2026-01-02", "2026-01-05", "2026-01-06"]  # Fri, Mon, Tue


def test_article_before_the_close_counts_for_the_same_day():
    # 15:00 UTC is 10:00 am in New York.
    assert trading_day_for("2026-01-05 15:00:00", TRADING_DAYS) == "2026-01-05"


def test_article_after_the_close_counts_for_the_next_trading_day():
    # 22:00 UTC is 5:00 pm in New York, after the 4 pm close.
    assert trading_day_for("2026-01-05 22:00:00", TRADING_DAYS) == "2026-01-06"


def test_friday_after_close_and_weekends_roll_to_monday():
    assert trading_day_for("2026-01-02 22:00:00", TRADING_DAYS) == "2026-01-05"  # Friday evening
    assert trading_day_for("2026-01-03 15:00:00", TRADING_DAYS) == "2026-01-05"  # Saturday


def test_article_newer_than_the_last_price_is_dropped():
    assert trading_day_for("2026-01-06 22:00:00", TRADING_DAYS) is None


def test_daily_sentiment_averages_and_counts():
    pairs = [
        ("2026-01-05 15:00:00", 0.5),
        ("2026-01-05 16:00:00", -0.1),
        ("2026-01-06 15:00:00", 0.2),
    ]
    daily = daily_sentiment(pairs, TRADING_DAYS)
    assert len(daily) == 2
    assert daily.loc["2026-01-05", "sentiment"] == pytest.approx(0.2)
    assert daily.loc["2026-01-05", "articles"] == 2


def test_price_table_forward_and_past_moves():
    prices = price_table([("2026-01-05", 100.0), ("2026-01-06", 110.0), ("2026-01-07", 121.0)])
    assert prices["forward_1d"].iloc[0] == pytest.approx(0.10)
    assert prices["past_1d"].iloc[1] == pytest.approx(0.10)
    assert pd.isna(prices["forward_1d"].iloc[2])  # no later day to compare with


def test_lag_correlation_finds_a_planted_one_day_lead():
    days = make_trading_days()
    sentiments = make_sentiments()
    price = 100.0
    price_rows = []
    article_pairs = []
    for i, day in enumerate(days):
        price_rows.append((day, price))
        article_pairs.append((day + " 15:00:00", sentiments[i]))
        price = price * (1 + 0.01 * sentiments[i])

    results = lag_correlations(price_table(price_rows), daily_sentiment(article_pairs, days))

    lead_one_day = None
    for result in results:
        if result["direction"] == SENTIMENT_LEADS and result["lag"] == 1:
            lead_one_day = result
    assert lead_one_day["correlation"] > 0.99
    assert lead_one_day["beyond_chance"] is True
