"""SQLite storage: collected items, sent history and API quota."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from shorts_scout.models import Item

PACIFIC = ZoneInfo("America/Los_Angeles")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    fetched_at REAL NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS items_fetched ON items (fetched_at);
CREATE TABLE IF NOT EXISTS sent_items (
    key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    sent_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS quota (
    name TEXT NOT NULL,
    day TEXT NOT NULL,
    used INTEGER NOT NULL,
    PRIMARY KEY (name, day)
);
"""


def pacific_day(now: datetime) -> str:
    """Google resets quota at midnight Pacific time."""
    return now.astimezone(PACIFIC).date().isoformat()


class Storage:
    def __init__(self, path: Path | str):
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute("PRAGMA secure_delete = ON")  # overwrite deleted data on disk
        self.db.executescript(_SCHEMA)

    def close(self) -> None:
        self.db.close()

    def save_items(self, items: Iterable[Item], now: datetime) -> None:
        with self.db:
            self.db.executemany(
                "INSERT INTO items VALUES (?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
                "source = excluded.source, fetched_at = excluded.fetched_at, data = excluded.data",
                [(i.key, i.source, now.timestamp(), i.model_dump_json()) for i in items],
            )

    def mark_sent(self, items: Iterable[Item], now: datetime) -> None:
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO sent_items VALUES (?, ?, ?)",
                [(i.key, i.title, now.timestamp()) for i in items],
            )

    def sent_since(self, since: datetime) -> dict[str, str]:
        rows = self.db.execute(
            "SELECT key, title FROM sent_items WHERE sent_at >= ?", (since.timestamp(),)
        )
        return dict(rows.fetchall())

    def take_quota(self, name: str, limit: int, now: datetime) -> bool:
        """Reserve one request. Atomic, and saved before the request is made."""
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO quota SELECT ?, ?, 1 WHERE ? > 0 "
                "ON CONFLICT (name, day) DO UPDATE SET used = used + 1 WHERE used < ?",
                (name, pacific_day(now), limit, limit),
            )
        return cursor.rowcount == 1

    def quota_used(self, name: str, now: datetime) -> int:
        row = self.db.execute(
            "SELECT used FROM quota WHERE name = ? AND day = ?", (name, pacific_day(now))
        ).fetchone()
        return row[0] if row else 0

    def purge(self, now: datetime, retention_days: int) -> int:
        """Delete everything collected before the retention window. Returns items removed."""
        cutoff = (now.astimezone(UTC) - timedelta(days=retention_days)).timestamp()
        with self.db:
            removed = self.db.execute("DELETE FROM items WHERE fetched_at < ?", (cutoff,)).rowcount
            self.db.execute("DELETE FROM sent_items WHERE sent_at < ?", (cutoff,))
            self.db.execute(
                "DELETE FROM quota WHERE day < ?", (pacific_day(now - timedelta(days=7)),)
            )
        return removed
