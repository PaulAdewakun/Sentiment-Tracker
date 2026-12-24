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

