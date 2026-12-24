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




# --- Sentiment ---------------------------------------------------------------

def test_positive_and_negative_headlines_score_correctly():
    assert score_headline("Exxon reports record profit, great quarter") > 0.3
    assert score_headline("Refinery fire causes terrible losses") < -0.3

