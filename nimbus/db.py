import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .settings import get_settings


@contextmanager
def connection():
    with psycopg.connect(get_settings().database_url, row_factory=dict_row) as conn:
        yield conn


def init_db() -> None:
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with connection() as conn:
        conn.execute("SELECT pg_advisory_lock(727272)")
        conn.execute(schema)
        conn.execute("SELECT pg_advisory_unlock(727272)")
        conn.commit()


def fetch_all(query: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
    with connection() as conn:
        return list(conn.execute(query, params).fetchall())


def fetch_one(query: str, params: tuple | dict = ()) -> dict[str, Any] | None:
    with connection() as conn:
        return conn.execute(query, params).fetchone()


def execute(query: str, params: tuple | dict = ()) -> None:
    with connection() as conn:
        conn.execute(query, params)
        conn.commit()


def trace(request_id: str, stage: str, payload: dict[str, Any]) -> None:
    execute(
        "INSERT INTO traces(request_id, stage, payload) VALUES (%s, %s, %s)",
        (request_id, stage, json.dumps(payload, ensure_ascii=False, default=str)),
    )
