"""MODEL: download company news from two free sources, score it, and save it.

Source 1 - Finnhub (needs a free key): up to a year of history, so it fills in the past.
    fetch_company_news  - downloads one date range for one ticker
    articles_to_rows    - reshapes the articles into rows and scores each headline
    ingest_news         - runs both for every ticker, one week at a time, and saves the results

Source 2 - Yahoo Finance via yfinance (no key): only the newest articles, but from
different publishers, and it keeps adding to the history each time you run it.
    fetch_yahoo_news         - downloads the newest articles for one ticker
    yahoo_articles_to_rows   - reshapes the articles into rows and scores each headline
    ingest_yahoo_news        - runs both for every ticker and saves the results

Each step is its own function so it can be tested on its own.
"""

import hashlib
import time
from datetime import date, datetime, timedelta, timezone

import requests
import yfinance as yf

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

# How many of the newest Yahoo articles to ask for per ticker.
YAHOO_NEWS_COUNT = 100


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
    """The date of the newest saved Finnhub article for a ticker, or None if there are none."""
    # Yahoo articles have negative ids (see yahoo_articles_to_rows), so
    # "article_id > 0" looks at Finnhub articles only. Otherwise a recent Yahoo
    # article would make Finnhub skip downloading the earlier history.
    result = query(
        conn,
        "SELECT MAX(published_at) FROM news_articles WHERE ticker = ? AND article_id > 0",
        (ticker,),
    )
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


# --- Yahoo Finance news (no key needed) -----------------------------------------

def fetch_yahoo_news(ticker):
    """Download the newest Yahoo Finance articles for one ticker.

    Yahoo only offers its latest articles. There is no way to ask for a date
    range, so this adds recent coverage but cannot fill in old history.
    """
    return yf.Ticker(ticker).get_news(count=YAHOO_NEWS_COUNT, tab="all")


def yahoo_articles_to_rows(ticker, articles):
    """Turn Yahoo's articles into a list of tuples, scoring each headline.

    Each Yahoo article looks like {"id": "...", "content": {"title": ..., "pubDate": ...}}.
    """
    rows = []
    for article in articles:
        content = article.get("content") or {}
        headline = content.get("title")
        yahoo_id = article.get("id") or content.get("id")
        published_text = content.get("pubDate") or content.get("displayTime")

        # Skip any article that is missing something we can't do without.
        if not headline or not yahoo_id or not published_text:
            continue

        try:
            published_at = datetime.fromisoformat(published_text.replace("Z", "+00:00"))
        except ValueError:
            continue  # a date we can't read
        if published_at.tzinfo is None:
            published_at = published_at.replace(tzinfo=timezone.utc)
        published_at = published_at.astimezone(timezone.utc)

        # Yahoo's ids are text, but our table needs a whole number. A hash turns
        # the text into the same number every time. The number is made NEGATIVE
        # so it can never clash with a Finnhub id, and so Finnhub's "where did I
        # stop?" check can ignore Yahoo articles.
        digest = hashlib.sha1(str(yahoo_id).encode("utf-8")).hexdigest()
        article_id = -int(digest[:15], 16)

        provider = content.get("provider")
        if isinstance(provider, dict):
            source = provider.get("displayName") or ""
        else:
            source = provider or ""

        link = content.get("canonicalUrl") or content.get("clickThroughUrl") or {}
        url = ""
        if isinstance(link, dict):
            url = link.get("url") or ""

        rows.append((
            ticker,
            article_id,
            published_at.strftime("%Y-%m-%d %H:%M:%S"),
            headline,
            content.get("summary") or content.get("description") or "",
            source,
            url,
            score_headline(headline),
        ))
    return rows


def ingest_yahoo_news(conn, tickers, fetcher=fetch_yahoo_news, pause_seconds=2):
    """Download and save the newest Yahoo news for every ticker. Returns {ticker: articles saved}.

    fetcher is the function used to download. The tests hand in a fake one.
    """
    stored = {}

    for i, ticker in enumerate(tickers):
        if i > 0:
            time.sleep(pause_seconds)  # short pause between Yahoo requests

        print(f"{ticker}: downloading the latest Yahoo Finance news...")
        try:
            articles = fetcher(ticker)
        except Exception as error:  # any download problem: skip this ticker
            print(f"  Failed to pull Yahoo news for {ticker}: {error}")
            continue

        rows = yahoo_articles_to_rows(ticker, articles)
        stored[ticker] = upsert_many(conn, NEWS_TABLE, NEWS_COLUMNS, rows)
        print(f"Stored {stored[ticker]} Yahoo articles for {ticker}")

    return stored