import pandas as pd
import pytest

from db import Database
from prices import PRICE_COLUMNS, PRICE_TABLE, history_to_rows, ingest_prices


def make_row(ticker="XOM", date="2026-01-02", close=100.0):
    return (ticker, date, 99.0, 101.0, 98.0, close, close, 1000, 0.0, 1.0)


def make_history(splits=(0.0, 0.0)):
    index = pd.DatetimeIndex(["2026-01-02", "2026-01-05"], tz="America/New_York")
    return pd.DataFrame(
        {
            "Open": [10.0, 11.0],
            "High": [12.0, 13.0],
            "Low": [9.0, 10.0],
            "Close": [11.0, 12.0],
            "Adj Close": [10.5, 11.5],
            "Volume": [1000, 2000],
            "Dividends": [0.0, 0.25],
            "Stock Splits": list(splits),
        },
        index=index,
    )


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "test.db") as database:
        yield database


def count_rows(db):
    return db.query(f"SELECT COUNT(*) FROM {PRICE_TABLE}")[0][0]


# --- Database ---------------------------------------------------------------

def test_schema_created_on_open(db):
    tables = db.query("SELECT name FROM sqlite_master WHERE type='table'")
    assert (PRICE_TABLE,) in tables


def test_upsert_is_idempotent(db):
    rows = [make_row(date="2026-01-02"), make_row(date="2026-01-03")]
    db.upsert_many(PRICE_TABLE, PRICE_COLUMNS, rows)
    db.upsert_many(PRICE_TABLE, PRICE_COLUMNS, rows)
    assert count_rows(db) == 2


def test_upsert_replaces_changed_values(db):
    db.upsert_many(PRICE_TABLE, PRICE_COLUMNS, [make_row(close=100.0)])
    db.upsert_many(PRICE_TABLE, PRICE_COLUMNS, [make_row(close=95.5)])
    assert db.query(f"SELECT close FROM {PRICE_TABLE}") == [(95.5,)]


def test_rejects_unsafe_identifiers(db):
    with pytest.raises(ValueError):
        db.upsert_many("prices; DROP TABLE x", PRICE_COLUMNS, [])
    with pytest.raises(ValueError):
        db.upsert_many(PRICE_TABLE, ["ticker", "date) VALUES (1"], [])


def test_failed_batch_rolls_back(db):
    good = make_row(date="2026-01-02")
    bad = ("XOM", None) + (0,) * 8  # date is NOT NULL
    with pytest.raises(Exception):
        db.upsert_many(PRICE_TABLE, PRICE_COLUMNS, [good, bad])
    assert count_rows(db) == 0


def test_connection_unavailable_outside_context(tmp_path):
    with pytest.raises(RuntimeError):
        Database(tmp_path / "x.db").query("SELECT 1")


# --- Price ingestion --------------------------------------------------------

def test_rows_match_column_order_and_types():
    rows = history_to_rows("XOM", make_history())
    assert len(rows) == 2
    assert all(len(row) == len(PRICE_COLUMNS) for row in rows)
    assert rows[0] == ("XOM", "2026-01-02", 10.0, 12.0, 9.0, 11.0, 10.5, 1000, 0.0, 1.0)
    assert rows[1][8] == 0.25  # dividend carried through


def test_zero_split_becomes_one_and_real_split_is_kept():
    rows = history_to_rows("XOM", make_history(splits=(0.0, 2.0)))
    assert rows[0][9] == 1.0
    assert rows[1][9] == 2.0


def test_ingest_stores_rows_and_skips_failures(db):
    def fake_fetcher(ticker):
        if ticker == "BAD":
            raise ValueError("no data")
        return make_history()

    pauses = []
    stored = ingest_prices(
        db, ["XOM", "BAD", "SU"], fetcher=fake_fetcher, pause_seconds=2, sleep=pauses.append
    )

    assert stored == {"XOM": 2, "SU": 2}
    assert count_rows(db) == 4
    assert pauses == [2, 2]  # between tickers only, none after the last


def test_ingest_is_rerunnable(db):
    for _ in range(2):
        ingest_prices(db, ["XOM"], fetcher=lambda t: make_history(), sleep=lambda s: None)
    assert count_rows(db) == 2