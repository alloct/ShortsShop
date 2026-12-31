"""Decides when ideas and alerts are posted: now, in the daily digest, or after quiet hours."""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from shorts_scout.config import Config, QuietHours
from shorts_scout.discord import Discord, build_embed
from shorts_scout.models import ReadyIdea, RunResult
from shorts_scout.storage import Storage

log = logging.getLogger(__name__)

NAMES = {
    "youtube": "YouTube",
    "rss": "News feeds",
    "steam": "Steam",
    "twitch": "Twitch",
    "ai": "The AI",
}


def is_urgent(ready: ReadyIdea, config: Config) -> bool:
    return (
        ready.idea.confidence == "high"
        and ready.idea.relevant_for_hours <= config.discord.urgent_within_hours
    )


def record(result: RunResult, config: Config, storage: Storage) -> None:
    """Save a run's ideas for posting, and note which parts worked."""
    for ready in result.ideas:
        storage.queue_idea(ready, is_urgent(ready, config))
    for report in result.reports:
        storage.record_health(report.name, report.ok, "; ".join(report.messages))
    if result.ai_ok is not None:
        storage.record_health("ai", result.ai_ok, result.ai_note)


def in_quiet_hours(quiet: QuietHours | None, local: time) -> bool:
    if quiet is None or quiet.start == quiet.end:
        return False
    if quiet.start < quiet.end:
        return quiet.start <= local < quiet.end
    return local >= quiet.start or local < quiet.end  # runs past midnight


def last_digest_slot(now: datetime, config: Config) -> datetime:
    """The most recent moment a digest was due."""
    local = now.astimezone(ZoneInfo(config.timezone))
    slot = datetime.combine(local.date(), config.discord.digest_time, local.tzinfo)
    if slot > local:
        slot = datetime.combine(
            local.date() - timedelta(days=1), config.discord.digest_time, local.tzinfo
        )
    return slot


def deliver(
    config: Config, storage: Storage, discord: Discord, now: datetime, everything: bool = False
) -> int:
    """Post whatever is due. Safe to call often. Returns the number of ideas posted.

    `everything` skips the wait for the digest and quiet hours, for runs a person started.
    """
    expired = storage.drop_expired_ideas(now)
    if expired:
        log.info("Dropped %d waiting ideas that are no longer timely", expired)
    if storage.moment("digest") is None:
        storage.set_moment("digest", now)  # first start: wait for the next digest time
    local_time = now.astimezone(ZoneInfo(config.timezone)).time()
    if not everything and in_quiet_hours(config.discord.quiet_hours, local_time):
        return 0

    for name, failures, message in storage.problems_to_report(config.discord.alert_after_failures):
        discord.post(
            content=f"⚠️ {NAMES.get(name, name)} failed {failures} runs in a row. {message}\n"
            "I'll keep trying and won't repeat this alert."
        )
        storage.mark_reported(name)

    posted = 0
    for idea_id, ready in storage.waiting_ideas(urgent=True):
        discord.post(embed=build_embed(ready))
        storage.remove_idea(idea_id)
        posted += 1

    if everything:
        for idea_id, ready in storage.waiting_ideas(urgent=False):
            discord.post(embed=build_embed(ready))
            storage.remove_idea(idea_id)
            posted += 1
    elif storage.moment("digest") < last_digest_slot(now, config):
        waiting = storage.waiting_ideas(urgent=False)
        for number, (idea_id, ready) in enumerate(waiting):
            heading = f"**Daily digest: {len(waiting)} idea{'s' * (len(waiting) != 1)}**"
            discord.post(content="" if number else heading, embed=build_embed(ready))
            storage.remove_idea(idea_id)
            posted += 1
        storage.set_moment("digest", now)
    if posted:
        log.info("Posted %d ideas to Discord", posted)
    return posted
