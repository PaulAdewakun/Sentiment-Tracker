"""Entry point: pull prices for the chosen tickers into the SQLite database.

Usage:
    pip install -r requirements.txt
    python main.py
"""

from db import connect
from prices import ingest_prices

# Curated basket of GICS Energy-sector tickers.
TICKERS = ["SU", "CNQ", "IMO", "SLB", "XOM"]

DB_PATH = "financialData.db"

# Pause between Yahoo Finance requests so we don't get throttled.
SECONDS_BETWEEN_CALLS = 2


def main():
    conn = connect(DB_PATH)
    stored = ingest_prices(conn, TICKERS, pause_seconds=SECONDS_BETWEEN_CALLS)
    conn.close()

    # Any ticker missing from the results failed to download.
    failed = []
    for ticker in TICKERS:
        if ticker not in stored:
            failed.append(ticker)

    if failed:
        print("Failed tickers: " + ", ".join(failed))
    else:
        print("Done pulling all data.")


if __name__ == "__main__":
    main()