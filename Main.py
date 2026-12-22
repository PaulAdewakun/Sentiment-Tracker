"""Entry point: pull prices for the configured tickers into SQLite.

Usage:
    pip install -r requirements.txt
    python main.py
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from db import Database
from prices import ingest_prices


@dataclass(frozen=True)
class Settings:
    """Immutable runtime configuration."""

    # Curated basket of GICS Energy-sector tickers.
    tickers: tuple[str, ...] = ("SU", "CNQ", "IMO", "SLB", "XOM")
    db_path: Path = Path("financialData.db")
    # Courtesy pause between Yahoo Finance requests to avoid throttling.
    seconds_between_calls: float = 2.0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = Settings()

    with Database(settings.db_path) as db:
        stored = ingest_prices(
            db, settings.tickers, pause_seconds=settings.seconds_between_calls
        )

    failed = [t for t in settings.tickers if t not in stored]
    if failed:
        logging.error("Failed tickers: %s", ", ".join(failed))
        return 1
    logging.info("Done pulling all data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())