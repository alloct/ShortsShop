"""SQLite storage: collected items, sent history and API quota."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from shorts_scout.models import Item, ReadyIdea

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
CREATE TABLE IF NOT EXISTS ideas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    urgent INTEGER NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS steam_players (
    appid INTEGER NOT NULL,
    at REAL NOT NULL,
    players INTEGER NOT NULL,
    PRIMARY KEY (appid, at)
);
CREATE TABLE IF NOT EXISTS ai_levels (
    model TEXT PRIMARY KEY,
    level TEXT NOT NULL,
    saved_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS health (
    name TEXT PRIMARY KEY,
    failures INTEGER NOT NULL,
    message TEXT NOT NULL,
    alerted INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS moments (
    name TEXT PRIMARY KEY,
    at REAL NOT NULL
);
"""


def pacific_day(now: datetime) -> str:
    """Google resets quota at midnight Pacific time."""
    return now.astimezone(PACIFIC).date().isoformat()


def utc_day(now: datetime) -> str:
    return now.astimezone(UTC).date().isoformat()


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

    def sent_since(self, since: datetime) -> dict[str, str]:
        rows = self.db.execute(
            "SELECT key, title FROM sent_items WHERE sent_at >= ?", (since.timestamp(),)
        )
        return dict(rows.fetchall())

    def take_quota(self, name: str, limit: int, now: datetime, day: str | None = None) -> bool:
        """Reserve one request. Atomic, and saved before the request is made.

        Days follow Pacific time, like YouTube's quota, unless `day` is given.
        """
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO quota SELECT ?, ?, 1 WHERE ? > 0 "
                "ON CONFLICT (name, day) DO UPDATE SET used = used + 1 WHERE used < ?",
                (name, day or pacific_day(now), limit, limit),
            )
        return cursor.rowcount == 1

    def quota_used(self, name: str, now: datetime, day: str | None = None) -> int:
        row = self.db.execute(
            "SELECT used FROM quota WHERE name = ? AND day = ?", (name, day or pacific_day(now))
        ).fetchone()
        return row[0] if row else 0

    def purge(self, now: datetime, retention_days: int) -> int:
        """Delete everything collected before the retention window. Returns items removed."""
        cutoff = (now.astimezone(UTC) - timedelta(days=retention_days)).timestamp()
        with self.db:
            removed = self.db.execute("DELETE FROM items WHERE fetched_at < ?", (cutoff,)).rowcount
            self.db.execute("DELETE FROM sent_items WHERE sent_at < ?", (cutoff,))
            self.db.execute("DELETE FROM ideas WHERE created_at < ?", (cutoff,))
            self.db.execute("DELETE FROM steam_players WHERE at < ?", (cutoff,))
            self.db.execute(
                "DELETE FROM quota WHERE day < ?", (pacific_day(now - timedelta(days=7)),)
            )
        return removed

    def save_players(self, appid: int, players: int, now: datetime) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO steam_players VALUES (?, ?, ?)",
                (appid, now.timestamp(), players),
            )

    def player_history(self, appid: int) -> list[tuple[datetime, int]]:
        rows = self.db.execute("SELECT at, players FROM steam_players WHERE appid = ?", (appid,))
        return [(datetime.fromtimestamp(at, UTC), players) for at, players in rows]

    # Ideas waiting to be posted. Each is deleted once it has been sent.

    def queue_idea(self, ready: ReadyIdea, urgent: bool) -> None:
        """Save the idea and mark its stories as used, together."""
        created = ready.created_at.timestamp()
        expires = created + ready.idea.relevant_for_hours * 3600
        with self.db:
            self.db.execute(
                "INSERT INTO ideas (created_at, expires_at, urgent, data) VALUES (?, ?, ?, ?)",
                (created, expires, urgent, ready.model_dump_json()),
            )
            self.db.executemany(
                "INSERT OR REPLACE INTO sent_items VALUES (?, ?, ?)",
                [(i.key, i.title, created) for i in ready.items],
            )

    def waiting_ideas(self, urgent: bool) -> list[tuple[int, ReadyIdea]]:
        rows = self.db.execute(
            "SELECT id, data FROM ideas WHERE urgent = ? ORDER BY id", (urgent,)
        ).fetchall()
        return [(row[0], ReadyIdea.model_validate_json(row[1])) for row in rows]

    def remove_idea(self, idea_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM ideas WHERE id = ?", (idea_id,))

    def drop_expired_ideas(self, now: datetime) -> int:
        with self.db:
            return self.db.execute(
                "DELETE FROM ideas WHERE expires_at <= ?", (now.timestamp(),)
            ).rowcount

    # Which kind of JSON output works for each AI model.

    def ai_level(self, model: str, now: datetime) -> str | None:
        """Forgets after 30 days, in case the model has gained a better level."""
        row = self.db.execute(
            "SELECT level FROM ai_levels WHERE model = ? AND saved_at >= ?",
            (model, (now - timedelta(days=30)).timestamp()),
        ).fetchone()
        return row[0] if row else None

    def save_ai_level(self, model: str, level: str, now: datetime) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO ai_levels VALUES (?, ?, ?) ON CONFLICT (model) DO UPDATE SET "
                "level = excluded.level, saved_at = excluded.saved_at "
                "WHERE level != excluded.level OR saved_at < ?",
                (model, level, now.timestamp(), (now - timedelta(days=30)).timestamp()),
            )

    # Failure counts, so a lasting problem is reported once.

    def record_health(self, name: str, ok: bool, message: str = "") -> None:
        with self.db:
            if ok:
                self.db.execute("DELETE FROM health WHERE name = ?", (name,))
            else:
                self.db.execute(
                    "INSERT INTO health VALUES (?, 1, ?, 0) ON CONFLICT (name) DO UPDATE SET "
                    "failures = failures + 1, message = excluded.message",
                    (name, message),
                )

    def problems_to_report(self, threshold: int) -> list[tuple[str, int, str]]:
        return self.db.execute(
            "SELECT name, failures, message FROM health WHERE failures >= ? AND alerted = 0 "
            "ORDER BY name",
            (threshold,),
        ).fetchall()

    def mark_reported(self, name: str) -> None:
        with self.db:
            self.db.execute("UPDATE health SET alerted = 1 WHERE name = ?", (name,))

    # When things last happened, so a restart doesn't repeat them.

    def moment(self, name: str) -> datetime | None:
        row = self.db.execute("SELECT at FROM moments WHERE name = ?", (name,)).fetchone()
        return datetime.fromtimestamp(row[0], UTC) if row else None

    def set_moment(self, name: str, at: datetime) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO moments VALUES (?, ?)", (name, at.timestamp()))
