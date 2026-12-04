"""Visitor counts for the site footer.

The warehouse DuckDB stays read-only. Counts live in a small SQLite file.
A browser is counted once per day. The visitor total is the number of
distinct browsers, not page views.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import uuid
from datetime import date
from typing import Any

WEB = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PATH = os.environ.get("SEPSIS_VISITS", os.path.join(WEB, "data", "visits.sqlite"))
_VID = re.compile(r"^[0-9a-f]{32}$")
_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    con = sqlite3.connect(PATH, timeout=5)
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS visitor (
            visitor_id TEXT NOT NULL,
            day TEXT NOT NULL,
            PRIMARY KEY (visitor_id, day)
        )
        """
    )
    return con


def record(visitor_id: str | None) -> tuple[str, dict[str, Any]]:
    vid = visitor_id if visitor_id and _VID.fullmatch(visitor_id) else uuid.uuid4().hex
    today = date.today().isoformat()
    with _lock:
        con = _connect()
        try:
            con.execute(
                "INSERT OR IGNORE INTO visitor (visitor_id, day) VALUES (?, ?)",
                (vid, today),
            )
            con.commit()
            total = con.execute("SELECT count(DISTINCT visitor_id) FROM visitor").fetchone()[0]
            today_n = con.execute("SELECT count(*) FROM visitor WHERE day = ?", (today,)).fetchone()[0]
            since = con.execute("SELECT min(day) FROM visitor").fetchone()[0]
        finally:
            con.close()
    return vid, {"visitors": int(total), "today": int(today_n), "since": since}
