"""Synthetic long history for exercising the viewer beyond its former limits."""

import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.gsc import SearchDay


def create_history(path: Path, rows_per_day: int = 1000) -> tuple[date, date]:
    first = date(2024, 1, 1)
    days = [(first + timedelta(days=i)).isoformat() for i in range(502)]
    prop = "sc-domain:example.com"
    page = "https://example.com/products"
    store_day(path, SearchDay(prop, first, (), 1, "visible_exhausted"))
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("DELETE FROM collection")
        conn.executemany("INSERT INTO collection VALUES(?,?,?,?,?,?)",
                         ((prop, day, "visible_exhausted", 1, rows_per_day, day)
                          for day in days))
        conn.executemany("INSERT INTO observation VALUES(?,?,?,?,?,?,?)",
                         ((prop, day, page, f"term {i:04d}", 1, 2, 3.0)
                          for day in days for i in range(rows_per_day)))
    return first, date.fromisoformat(days[-1])
