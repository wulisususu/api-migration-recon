from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from fastapi import Request


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(request.app.state.db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()
