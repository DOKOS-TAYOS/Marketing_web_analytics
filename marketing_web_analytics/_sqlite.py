"""Shared SQLite connection policies for internal stores and analytics reads."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic


def connect_untrusted(path: Path | str, *, timeout: float = 5.0,
                      uri: bool = False) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=timeout, uri=uri)
    try:
        connection.execute("PRAGMA trusted_schema=OFF")
    except BaseException:
        connection.close()
        raise
    return connection


@contextmanager
def read_analytics(uri: str, *, timeout: float = 5.0,
                   deadline_seconds: float | None = None) -> Iterator[sqlite3.Connection]:
    with closing(connect_untrusted(uri, timeout=timeout, uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        if deadline_seconds is not None:
            deadline = monotonic() + deadline_seconds
            connection.set_progress_handler(lambda: int(monotonic() >= deadline), 10_000)
        if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Unsupported analytics schema version")
        yield connection
