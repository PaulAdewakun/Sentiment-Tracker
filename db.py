"""Database helpers: open the database, create tables, save rows, run queries.

Every other file talks to the database through these functions, so all of the
database code (and the safety checks) live in this one file.
"""

import sqlite3
import string

# A table or column name may only contain letters, digits and underscores,
# and may not start with a digit. These are the allowed characters.
FIRST_CHARACTERS = string.ascii_letters + "_"
OTHER_CHARACTERS = string.ascii_letters + string.digits + "_"

PRICE_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_adjusted_prices (
    ticker             TEXT    NOT NULL,
    date               TEXT    NOT NULL,
    open               REAL,
    high               REAL,
    low                REAL,
    close              REAL,
    adjusted_close     REAL,
    volume             INTEGER,
    dividend_amount    REAL,
    split_coefficient  REAL,
    PRIMARY KEY (ticker, date)
)
"""

# Every table the project uses. Later phases (news, sentiment) get added here.
SCHEMA_STATEMENTS = [PRICE_SCHEMA]


def check_name(name):
    """Make sure a table or column name is safe, then return it.

    Table and column names can't be passed to SQL as "?" placeholders, so they
    get pasted into the SQL text. 
    """
    # "or" stops at the first True, so name[0] is never read on an empty name.
    if name == "" or name[0] not in FIRST_CHARACTERS:
        raise ValueError(f"Invalid name: '{name}'")

    for character in name:
        if character not in OTHER_CHARACTERS:
            raise ValueError(f"Invalid name: '{name}'")

    return name


def create_tables(conn):
    """Create every table in SCHEMA_STATEMENTS (existing tables are left alone)."""
    for statement in SCHEMA_STATEMENTS:
        conn.execute(statement)
    conn.commit()


def connect(path):
    """Open the database file (creating it if needed) and make sure tables exist.

    Returns the connection. Call conn.close() when you are finished with it.
    """
    conn = sqlite3.connect(path)
    create_tables(conn)
    return conn

