import os

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://arsin:arsin@localhost:5432/arsin_portal")

pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=8, open=False, kwargs={"row_factory": dict_row})


def q(sql: str, params=None) -> list[dict]:
    with pool.connection() as con:
        return con.execute(sql, params or ()).fetchall()


def q1(sql: str, params=None) -> dict | None:
    rows = q(sql, params)
    return rows[0] if rows else None
