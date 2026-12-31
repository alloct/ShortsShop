"""Keeps running: a scouting run every few hours and a delivery check every minute."""

from __future__ import annotations

import logging
import signal
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from shorts_scout.storage import Storage

log = logging.getLogger(__name__)

TICK_SECONDS = 60


def run_due(storage: Storage, every_hours: int, now: datetime) -> bool:
    last = storage.moment("run")
    # A last run "in the future" means the clock was changed.
    return last is None or last > now or now - last >= timedelta(hours=every_hours)


def tick(
    storage: Storage,
    every_hours: int,
    now: datetime,
    scout: Callable[[datetime], None],
    post: Callable[[datetime], None],
) -> None:
    """One step. Problems are logged so the next step still happens."""
    if run_due(storage, every_hours, now):
        storage.set_moment("run", now)  # saved first, so a crash can't cause a rapid loop
        try:
            scout(now)
        except Exception:
            log.exception("The run failed. The next one will go ahead as planned.")
    try:
        post(now)
    except Exception as exc:
        log.warning("Couldn't post to Discord, will try again: %s", exc)


def run_forever(
    storage: Storage,
    every_hours: int,
    scout: Callable[[datetime], None],
    post: Callable[[datetime], None],
) -> None:
    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())
    log.info("Started. Scouting every %d hours. Press Ctrl+C to stop.", every_hours)
    while not stop.is_set():
        tick(storage, every_hours, datetime.now(UTC), scout, post)
        stop.wait(TICK_SECONDS)
    log.info("Stopped.")
