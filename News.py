"""MODEL: download company news from Finnhub, score it, and save it.

Three steps, each in its own function so each can be tested on its own:
    fetch_company_news  - downloads one date range for one ticker (needs internet and a key)
    articles_to_rows    - reshapes downloaded articles into rows and scores each headline
    ingest_news         - runs both for every ticker, one week at a time, and saves the results
"""

import time
from datetime import date, datetime, timedelta, timezone

import requests

from db import query, upsert_many
from sentiment import score_headline

NEWS_TABLE = "news_articles"

# The column names, in the same order as the values in each row tuple below.
NEWS_COLUMNS = [
    "ticker",
    "article_id",
    "published_at",
    "headline",
    "summary",
    "source",
    "url",
    "sentiment",
]

FINNHUB_URL = "https://finnhub.io/api/v1/company-news"

# Ask for one week of news per request. Short windows keep each reply small.
WINDOW_DAYS = 7

# If one request returns this many articles, the reply may have been cut off.
MAX_ARTICLES_PER_CALL = 250


def fetch_company_news(ticker, start, end, api_key):
    """Download the news for one ticker between two dates (as "YYYY-MM-DD" text)."""
    params = {"symbol": ticker, "from": start, "to": end}
    headers = {"X-Finnhub-Token": api_key}  # the key travels in a header, not the URL

    for attempt in range(2):
        response = requests.get(FINNHUB_URL, params=params, headers=headers, timeout=30)
        if response.status_code != 429:
            break
        time.sleep(30)  # 429 means "too many requests": wait, then try once more

    if response.status_code in (401, 403):
        raise PermissionError(
            "Finnhub refused the request (HTTP " + str(response.status_code) + "). "
            "Check that the API key is copied correctly."
        )
    response.raise_for_status()  # any other HTTP error becomes a Python error

    articles = response.json()
    if not isinstance(articles, list):
        raise ValueError(f"Unexpected reply from Finnhub: {articles}")
    return articles


def articles_to_rows(ticker, articles):
    """Turn Finnhub's articles into a list of tuples, scoring each headline."""
    rows = []
    for article in articles:
        headline = article.get("headline")
        article_id = article.get("id")
        timestamp = article.get("datetime")  # seconds since 1970, in UTC

        # Skip any article that is missing something we can't do without.
        if not headline or article_id is None or not timestamp:
            continue

        published_at = datetime.fromtimestamp(timestamp, tz=timezone.utc)

        rows.append((
            ticker,
            article_id,
            published_at.strftime("%Y-%m-%d %H:%M:%S"),
            headline,
            article.get("summary", ""),
            article.get("source", ""),
            article.get("url", ""),
            score_headline(headline),
        ))
    return rows


def date_windows(start, end, days=WINDOW_DAYS):
    """Split start..end (both dates) into consecutive ranges of up to `days` days.

    Returns a list of (window_start, window_end) pairs as "YYYY-MM-DD" text.
    """
    windows = []
    window_start = start
    while window_start <= end:
        window_end = min(window_start + timedelta(days=days - 1), end)
        windows.append((window_start.isoformat(), window_end.isoformat()))
        window_start = window_end + timedelta(days=1)
    return windows


def latest_news_date(conn, ticker):
    """The date of the newest saved article for a ticker, or None if there are none."""
    result = query(conn, "SELECT MAX(published_at) FROM news_articles WHERE ticker = ?", (ticker,))
    newest = result[0][0]
    if newest is None:
        return None
    return date.fromisoformat(newest[:10])  # keep just "YYYY-MM-DD"


def ingest_news(conn, tickers, api_key, fetcher=fetch_company_news,
                pause_seconds=1.1, days_back=365, today=None):
    """Download and save news for every ticker. Returns {ticker: articles saved}.

    The first run goes back `days_back` days. Later runs only download what is
    new since the newest saved article. Finnhub's free plan allows 60 requests
    a minute, so we pause between requests.

    fetcher is the function used to download. It defaults to the real one, but
    the tests hand in a fake so they don't need the internet or a key.
    today is only set by the tests, so that they don't depend on the real date.
    """
    if today is None:
        today = date.today()

    stored = {}

    for ticker in tickers:
        latest = latest_news_date(conn, ticker)
        if latest is None:
            start = today - timedelta(days=days_back)
        else:
            start = latest - timedelta(days=1)  # overlap a day so nothing is missed

        windows = date_windows(start, today)
        print(f"{ticker}: downloading news in {len(windows)} request(s)...")

        total = 0
        for window_start, window_end in windows:
            try:
                articles = fetcher(ticker, window_start, window_end, api_key)
            except PermissionError:
                raise  # a bad key fails every request, so stop everything here
            except Exception as error:  # any other problem: skip this one week
                print(f"  Failed {ticker} {window_start} to {window_end}: {error}")
                time.sleep(pause_seconds)
                continue

            if len(articles) >= MAX_ARTICLES_PER_CALL:
                print(f"  Warning: {ticker} {window_start} to {window_end} returned "
                      f"{len(articles)} articles, so some may be missing.")

            rows = articles_to_rows(ticker, articles)
            total += upsert_many(conn, NEWS_TABLE, NEWS_COLUMNS, rows)
            time.sleep(pause_seconds)

        stored[ticker] = total
        print(f"Stored {total} articles for {ticker}")

    return stored