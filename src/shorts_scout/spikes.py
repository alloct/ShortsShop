"""Finds unusual player counts by comparing a game with its own history.

Player counts follow a daily rhythm, so a reading is only compared with readings taken at about
the same time on earlier days. Until there are enough of those days, nothing is ever flagged.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median

from shorts_scout.config import SpikeSettings

DAY = timedelta(days=1)
SAME_TIME = timedelta(hours=2)
NORMAL_SWINGS = 4  # how many times the game's typical day-to-day swing counts as unusual


def usual_players(
    history: list[tuple[datetime, int]], now: datetime, min_days: int
) -> tuple[float, float] | None:
    """The usual count at this time of day and its typical swing, or None if it's too early."""
    closest: dict[int, tuple[timedelta, int]] = {}
    for at, players in history:
        age = now - at
        days_ago = round(age / DAY)
        gap = abs(age - days_ago * DAY)
        # One reading per day, so extra manual runs can't outvote other days.
        if days_ago >= 1 and gap <= SAME_TIME and gap < closest.get(days_ago, (DAY, 0))[0]:
            closest[days_ago] = (gap, players)
    if len(closest) < min_days:
        return None
    counts = [players for _, players in closest.values()]
    middle = median(counts)
    return middle, median(abs(c - middle) for c in counts)


def find_spike(
    history: list[tuple[datetime, int]], players: int, now: datetime, settings: SpikeSettings
) -> int | None:
    """Return the usual count if `players` is unusually high, else None."""
    usual = usual_players(history, now, settings.min_history_days)
    if usual is None:
        return None
    middle, swing = usual
    needed = max(
        middle * (1 + settings.min_rise_percent / 100),
        middle + settings.min_extra_players,
        middle + NORMAL_SWINGS * swing,
    )
    return round(middle) if players >= needed else None
