"""Price ingestion: download prices from Yahoo, reshape them, save them.

Three steps, each in its own function so each can be tested on its own:
    fetch_history    - downloads from Yahoo (needs internet)
    history_to_rows  - reshapes the downloaded table into rows (no internet)
    ingest_prices    - runs both steps for every ticker and saves the results
"""

import time

import yfinance as yf

from db import upsert_many

PRICE_TABLE = "daily_adjusted_prices"

# The column names, in the same order as the values in each row tuple below.
PRICE_COLUMNS = [
    "ticker",
    "date",
    "open",
    "high",
    "low",
    "close",
    "adjusted_close",
    "volume",
    "dividend_amount",
    "split_coefficient",
]

# Yahoo writes 0 when there was no stock split that day. Our table uses 1.0.
NO_SPLIT = 1.0


def fetch_history(ticker):
    """Download the full daily price history for one ticker."""
    # auto_adjust=False keeps the raw "Close" next to a separate "Adj Close".
    history = yf.Ticker(ticker).history(period="max", auto_adjust=False, actions=True)
    if history.empty:
        raise ValueError(f"No data returned for {ticker}")
    return history


def history_to_rows(ticker, history):
    """Turn Yahoo's table into a list of tuples, one tuple per trading day."""
    rows = []
    for date, row in history.iterrows():
        split = float(row["Stock Splits"])
        if split == 0:
            split = NO_SPLIT

        rows.append((
            ticker,
            date.strftime("%Y-%m-%d"),
            float(row["Open"]),
            float(row["High"]),
            float(row["Low"]),
            float(row["Close"]),
            float(row["Adj Close"]),
            int(row["Volume"]),
            float(row["Dividends"]),
            split,
        ))
    return rows


def ingest_prices(conn, tickers, fetcher=fetch_history, pause_seconds=2):
    """Download and save prices for every ticker.

    Returns a dictionary of {ticker: rows saved} for the tickers that worked.
    A ticker that fails is skipped so it can't stop the others.

    fetcher is the function used to download. It defaults to the real one, but
    the tests hand in a fake so they don't need the internet.
    """
    stored = {}

    for i, ticker in enumerate(tickers):
        if i > 0:
            time.sleep(pause_seconds)  # short pause between Yahoo requests

        print(f"Pulling {ticker} ({i + 1}/{len(tickers)})...")

        try:
            history = fetcher(ticker)
        except Exception as error:  # any download problem: skip this ticker
            print(f"Failed to pull {ticker}: {error}")
            continue

        rows = history_to_rows(ticker, history)
        stored[ticker] = upsert_many(conn, PRICE_TABLE, PRICE_COLUMNS, rows)
        print(f"Stored {stored[ticker]} rows for {ticker}")

    return stored