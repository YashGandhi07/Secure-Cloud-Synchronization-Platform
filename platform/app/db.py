"""Database access. Each transaction states whose data it may touch; PostgreSQL row-level security enforces it.

Two pools, because a request that holds one connection and waits for another can deadlock with others doing the same:
- `held`: open for a whole request. At most HELD requests are admitted (deps.admitted), so taking one never waits.
- short: opened and closed inside one function. May be used while a held one is open, but never while a short one is."""
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import settings


HELD, SHORT = 8, 6


@lru_cache
def pool(held: bool = False) -> ConnectionPool:
    return ConnectionPool(settings().database_url, min_size=1, max_size=HELD if held else SHORT, timeout=5, open=True,
                          check=ConnectionPool.check_connection, kwargs={"row_factory": dict_row})


@contextmanager
def tx(user_id=None, mode: str = "", held: bool = False) -> Iterator[psycopg.Connection]:
    """One transaction: committed on success, rolled back on any exception. Settings end with the transaction."""
    with pool(held).connection() as conn:
        conn.execute("select set_config('app.user_id', %s, true), set_config('app.mode', %s, true)",
                     (str(user_id) if user_id else "", mode))
        yield conn


def close() -> None:
    pool(True).close()
    pool(False).close()
