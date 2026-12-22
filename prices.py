"""Price ingestion: fetch from yfinance, reshape into rows, persist.

The pipeline is split into three steps so each can be tested alone:
``fetch_history`` (network), ``history_to_rows`` (pure), ``ingest_prices``
(orchestration).
"""

from __future__ import annotations

import logging
import time
from typing import Callable, Iterable

import pandas as pd
import yfinance as yf

from db import Database

logger = logging.getLogger(__name__)

PRICE_TABLE = "daily_adjusted_prices"
PRICE_COLUMNS = (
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
)

# yfinance reports 0 for "no split today"; our schema uses 1.0 (a 1-for-1 split).
_NO_SPLIT = 1.0

HistoryFetcher = Callable[[str], pd.DataFrame]


def fetch_history(ticker: str) -> pd.DataFrame:
    """Download full daily history for one ticker. The only network call here."""
    # auto_adjust=False keeps a separate "Adj Close" column next to raw "Close".
    history = yf.Ticker(ticker).history(period="max", auto_adjust=False, actions=True)
    if history.empty:
        raise ValueError(f"No data returned for {ticker}")
    return history


def history_to_rows(ticker: str, history: pd.DataFrame) -> list[tuple]:
    """Convert a yfinance DataFrame into tuples matching ``PRICE_COLUMNS``."""
    rows = []
    for timestamp, row in history.iterrows():
        split = float(row["Stock Splits"])
        rows.append(
            (
                ticker,
                timestamp.strftime("%Y-%m-%d"),
                float(row["Open"]),
                float(row["High"]),
                float(row["Low"]),
                float(row["Close"]),
                float(row["Adj Close"]),
                int(row["Volume"]),
                float(row["Dividends"]),
                split if split != 0 else _NO_SPLIT,
            )
        )
    return rows


def ingest_prices(
    db: Database,
    tickers: Iterable[str],
    fetcher: HistoryFetcher = fetch_history,
    pause_seconds: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, int]:
    """Fetch and store prices for each ticker; return rows stored per success.

    One failing ticker is logged and skipped so it can't abort the others.
    ``fetcher`` and ``sleep`` are injectable so tests need no network or delay.
    """
    tickers = list(tickers)
    stored: dict[str, int] = {}

    for position, ticker in enumerate(tickers, start=1):
        logger.info("Pulling %s (%d/%d)...", ticker, position, len(tickers))
        try:
            history = fetcher(ticker)
        except Exception as exc:  # third-party/network boundary: isolate failures
            logger.warning("Failed to pull %s: %s", ticker, exc)
        else:
            rows = history_to_rows(ticker, history)
            stored[ticker] = db.upsert_many(PRICE_TABLE, PRICE_COLUMNS, rows)
            logger.info("Stored %d rows for %s", stored[ticker], ticker)

        if position < len(tickers):
            sleep(pause_seconds)

    return stored