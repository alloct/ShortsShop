"""Checks everything and explains how to fix what's wrong. Posts nothing."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import httpx

from shorts_scout import checks
from shorts_scout.ai.client import AI_QUOTA
from shorts_scout.ai.presets import resolve
from shorts_scout.config import Config, ConfigError, Secrets
from shorts_scout.discord import webhook_url
from shorts_scout.logs import redact
from shorts_scout.sources.base import Context
from shorts_scout.sources.youtube import SEARCH_QUOTA
from shorts_scout.storage import Storage, utc_day


class Doctor:
    def __init__(self, say: Callable[[str], None] = print):
        self.say = say
        self.problems = 0

    def check(self, name: str, test: Callable[[], str]) -> bool:
        try:
            message = test()
        except (checks.CheckFailed, ConfigError) as exc:
            self.problems += 1
            self.say(redact(f"[FIX]  {name}: {exc}"))
            return False
        self.say(redact(f"[ OK ] {name}: {message}"))
        return True

    def note(self, name: str, message: str) -> None:
        self.say(redact(f"[ -- ] {name}: {message}"))


def run_doctor(
    config: Config,
    secrets: Secrets,
    storage: Storage,
    client: httpx.Client,
    now: datetime | None = None,
    say: Callable[[str], None] = print,
) -> int:
    """Return the number of problems found."""
    now = now or datetime.now(UTC)
    doctor = Doctor(say)

    if config.youtube.enabled:
        key = secrets.youtube_api_key
        if key is None:
            doctor.problems += 1
            say(
                "[FIX]  YouTube: No key. Add YOUTUBE_API_KEY to .env, or set youtube.enabled "
                "to false in config.yaml."
            )
        else:
            doctor.check("YouTube", lambda: checks.check_youtube(client, key.get_secret_value()))
        budget = config.youtube.daily_search_budget
        used = storage.quota_used(SEARCH_QUOTA, now)
        doctor.note("YouTube searches", f"{used} of {budget} used today (resets midnight Pacific).")
        per_day = len(config.youtube.queries) * (24 // config.run_every_hours)
        if per_day > budget:
            doctor.note(
                "YouTube searches",
                f"Your settings need {per_day} a day, more than the budget of {budget}. "
                "Use fewer queries or run less often.",
            )
    else:
        doctor.note("YouTube", "Switched off.")

    if config.rss.enabled:
        for feed in config.rss.feeds:
            doctor.check(
                feed.name,
                lambda feed=feed: checks.check_feed(client, feed, now, config.rss.max_age_hours),
            )
    else:
        doctor.note("News feeds", "Switched off.")

    tracked = [g.steam_appid for g in config.known_games if g.steam_appid]
    if config.steam.enabled and tracked:
        doctor.check("Steam", lambda: checks.check_steam(client, tracked[0]))
        days = max(
            (len({at.date() for at, _ in storage.player_history(a)}) for a in tracked), default=0
        )
        needed = config.steam.spike.min_history_days
        if days <= needed:
            doctor.note("Steam history", f"{days} days so far. Rises are spotted after {needed}.")
    else:
        doctor.note("Steam", "Switched off.")

    if config.twitch.enabled:
        if secrets.twitch_client_id and secrets.twitch_client_secret:
            ctx = Context(config, secrets, storage, client, now)
            doctor.check("Twitch", lambda: checks.check_twitch(ctx))
        else:
            doctor.note("Twitch", "Switched on, but it has no credentials, so it is skipped.")
    else:
        doctor.note("Twitch", "Switched off.")

    def ai() -> str:
        return checks.check_ai(client, resolve(config.ai, secrets), storage, config, now)

    doctor.check("AI", ai)
    used = storage.quota_used(AI_QUOTA, now, utc_day(now))
    doctor.note("AI requests", f"{used} of {config.ai.max_requests_per_day} used today.")
    if config.ai.preset == "openrouter" and not config.ai.base_url and secrets.ai_api_key:
        quota = checks.openrouter_quota(client, secrets.ai_api_key.get_secret_value())
        doctor.note("OpenRouter", quota or "It didn't report a free-model quota for this key.")
    if not config.ai.share_youtube_with_ai and config.youtube.enabled:
        doctor.note("YouTube and AI", "Sharing is off, so ideas come from news and Steam.")

    doctor.check("Discord", lambda: checks.check_webhook(client, webhook_url(secrets)))

    count = doctor.problems
    say("\nEverything works." if not count else f"\n{count} thing{'s' * (count > 1)} to fix.")
    return count
