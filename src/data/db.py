import os
import contextvars
from contextlib import contextmanager
import psycopg
from psycopg.rows import dict_row

_active_connection = contextvars.ContextVar("active_connection", default=None)


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Put it in .env or export it (see AGENTS.md).")
    return url


def ping(conn_str: str | None = None, timeout_seconds: int = 5) -> None:
    """Raises when the database cannot be reached or cannot answer the cheapest query in time."""
    with psycopg.connect(conn_str or database_url(), connect_timeout=timeout_seconds) as conn:
        # SET LOCAL lasts for this transaction only, so it also works through Neon's pooler
        conn.execute(f"SET LOCAL statement_timeout = {int(timeout_seconds) * 1000}")
        conn.execute("SELECT 1")


def get_connection(conn_str: str | None = None):
    return psycopg.connect(conn_str or database_url(), row_factory=dict_row)


@contextmanager
def get_cursor(conn_str: str | None = None):
    conn = _active_connection.get()
    if conn is not None:
        with conn.cursor() as cur:
            yield cur
    else:
        with get_connection(conn_str) as conn:
            with conn.cursor() as cur:
                yield cur
            conn.commit()


@contextmanager
def transaction(conn_str: str | None = None):
    """
    Global lock order: the event row first, then the rooms in ascending id. Never the other way round.
    """
    existing_conn = _active_connection.get()
    if existing_conn is not None:
        yield existing_conn
        return

    conn = get_connection(conn_str)
    token = _active_connection.set(conn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        _active_connection.reset(token)
        conn.close()
