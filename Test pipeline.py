import pandas as pd
import pytest

from db import check_name, connect, query, upsert_many
from prices import PRICE_COLUMNS, PRICE_TABLE, history_to_rows, ingest_prices

# Each test makes its own database with connect(":memory:"). That is a
# temporary database kept in memory only, so no files are created or left over.


def make_row(ticker="XOM", date="2026-01-02", close=100.0):
    """One valid row, in the same column order as PRICE_COLUMNS."""
    return (ticker, date, 99.0, 101.0, 98.0, close, close, 1000, 0.0, 1.0)


def make_history(splits=(0.0, 0.0)):
    """A small fake table shaped like what Yahoo returns (two trading days)."""
    dates = pd.to_datetime(["2026-01-02", "2026-01-05"])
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
        index=dates,
    )


def fake_fetcher(ticker):
    """Stands in for the Yahoo download. Fails for the ticker 'BAD'."""
    if ticker == "BAD":
        raise ValueError("no data")
    return make_history()


def count_rows(conn):
    return query(conn, f"SELECT COUNT(*) FROM {PRICE_TABLE}")[0][0]


# --- Database ---------------------------------------------------------------

def test_tables_created_by_connect():
    conn = connect(":memory:")
    tables = query(conn, "SELECT name FROM sqlite_master WHERE type='table'")
    assert (PRICE_TABLE,) in tables


def test_check_name_accepts_good_names():
    for name in ["ticker", "adjusted_close", "_x1"]:
        assert check_name(name) == name


def test_check_name_rejects_bad_names():
    # pytest.raises passes only if the code inside raises that error.
    for name in ["", "1abc", "my-col", "a b", "x; DROP TABLE t", "abc\n"]:
        with pytest.raises(ValueError):
            check_name(name)


def test_upsert_is_idempotent():
    conn = connect(":memory:")
    rows = [make_row(date="2026-01-02"), make_row(date="2026-01-03")]
    upsert_many(conn, PRICE_TABLE, PRICE_COLUMNS, rows)
    upsert_many(conn, PRICE_TABLE, PRICE_COLUMNS, rows)  # same rows again
    assert count_rows(conn) == 2


def test_upsert_replaces_changed_values():
    conn = connect(":memory:")
    upsert_many(conn, PRICE_TABLE, PRICE_COLUMNS, [make_row(close=100.0)])
    upsert_many(conn, PRICE_TABLE, PRICE_COLUMNS, [make_row(close=95.5)])
    assert query(conn, f"SELECT close FROM {PRICE_TABLE}") == [(95.5,)]


def test_upsert_rejects_unsafe_names():
    conn = connect(":memory:")
    with pytest.raises(ValueError):
        upsert_many(conn, "prices; DROP TABLE x", PRICE_COLUMNS, [])
    with pytest.raises(ValueError):
        upsert_many(conn, PRICE_TABLE, ["ticker", "date) VALUES (1"], [])


def test_failed_batch_rolls_back():
    conn = connect(":memory:")
    good = make_row(date="2026-01-02")
    # The date is None, which the table does not allow (date is NOT NULL).
    bad = ("XOM", None, 99.0, 101.0, 98.0, 100.0, 100.0, 1000, 0.0, 1.0)
    with pytest.raises(Exception):
        upsert_many(conn, PRICE_TABLE, PRICE_COLUMNS, [good, bad])
    assert count_rows(conn) == 0  # the good row was undone too


# --- Price ingestion --------------------------------------------------------

def test_rows_match_column_order_and_types():
    rows = history_to_rows("XOM", make_history())
    assert len(rows) == 2
    for row in rows:
        assert len(row) == len(PRICE_COLUMNS)
    assert rows[0] == ("XOM", "2026-01-02", 10.0, 12.0, 9.0, 11.0, 10.5, 1000, 0.0, 1.0)
    assert rows[1][8] == 0.25  # the dividend ended up in the right slot


def test_zero_split_becomes_one_and_real_split_is_kept():
    rows = history_to_rows("XOM", make_history(splits=(0.0, 2.0)))
    assert rows[0][9] == 1.0
    assert rows[1][9] == 2.0


def test_ingest_stores_rows_and_skips_failures():
    conn = connect(":memory:")
    stored = ingest_prices(
        conn, ["XOM", "BAD", "SU"], fetcher=fake_fetcher, pause_seconds=0
    )
    assert stored == {"XOM": 2, "SU": 2}  # BAD was skipped
    assert count_rows(conn) == 4          # 2 tickers x 2 days


def test_ingest_is_rerunnable():
    conn = connect(":memory:")
    ingest_prices(conn, ["XOM"], fetcher=fake_fetcher, pause_seconds=0)
    ingest_prices(conn, ["XOM"], fetcher=fake_fetcher, pause_seconds=0)
    assert count_rows(conn) == 2  # no duplicates