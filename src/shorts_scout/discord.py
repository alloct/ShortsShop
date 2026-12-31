"""Builds Discord messages and posts them through a webhook."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

from shorts_scout.config import ConfigError, Secrets
from shorts_scout.http import RETRY_STATUSES, retry_after
from shorts_scout.logs import redact
from shorts_scout.models import Item, ReadyIdea

log = logging.getLogger(__name__)

WEBHOOK = re.compile(
    r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+(?:\?\S*)?"
)
COLOURS = {"high": 0x2ECC71, "medium": 0xF1C40F, "low": 0x95A5A6}
MAX_WAIT = 60.0


class DiscordError(Exception):
    pass


def size(text: str) -> int:
    """Length the strict way: emoji count as two."""
    return len(text.encode("utf-16-le")) // 2


def clip(text: str, limit: int) -> str:
    if size(text) <= limit:
        return text
    while size(text) > limit - 1:
        text = text[:-1]
    return text.rstrip().rstrip("\\") + "…"


def plain(text: str) -> str:
    """Stop outside text from acting as Discord formatting, links or mentions."""
    text = re.sub(r"([\\*_~`|>#\[\]()<@])", r"\\\1", text)
    return text.replace("://", r":\/\/")  # reads the same, but isn't clickable


# Discord shows backslashes inside link text, so lookalikes are used there instead.
_LINK_TEXT = str.maketrans("[]\\*_~`|<>", "()/∗_∼'│‹›")


def link_text(text: str) -> str:
    """Like plain(), for the words of a link."""
    return text.translate(_LINK_TEXT).replace("://", "∶//")


def _source_line(item: Item) -> str:
    url = item.url.replace("(", "%28").replace(")", "%29")
    line = f"• {plain(item.publisher)}: [{link_text(clip(item.title, 100))}]({url})"
    if item.youtube:
        info = item.youtube
        parts = [f"by {plain(clip(info.channel, 50))}"]
        if info.view_count is not None:
            parts.append(f"{info.view_count} views")
        if info.like_count is not None:
            parts.append(f"{info.like_count} likes")
        line += f"\n  {', '.join(parts)}"
    return line


def _sources(items: list[Item], limit: int) -> str:
    """Whole lines only, so a link is never cut in half."""
    lines: list[str] = []
    for item in items:
        line = _source_line(item)
        if size("\n".join([*lines, line])) > limit:
            continue
        lines.append(line)
    return "\n".join(lines) or "See the original sites"


def duration(hours: int) -> str:
    return f"about {hours} hours" if hours < 48 else f"about {round(hours / 24)} days"


def build_embed(ready: ReadyIdea) -> dict[str, Any]:
    """One embed per idea. The limits below add up to less than Discord's 6000 total."""
    idea = ready.idea
    label = "[RUMOUR] " if idea.is_rumour else ""
    outline = "\n".join(
        f"`{b.start_second}-{b.end_second}s` {plain(clip(b.action, 200))}" for b in idea.beats
    )
    footage = (
        "\n".join(f"• {plain(clip(f, 150))}" for f in idea.footage_needed) or "Nothing special"
    )
    checks = "\n".join(f"• {plain(clip(c, 150))}" for c in idea.to_check)
    stamp = int(ready.created_at.timestamp())
    fields = [
        (
            "First 2 seconds",
            f"Say: “{plain(idea.hook_line)}”\nShow: {plain(idea.hook_visual)}",
            600,
        ),
        ("Outline", outline, 1000),
        ("Footage needed", footage, 500),
        *([("Check first", checks, 500)] if checks else []),
        ("Why now", plain(idea.why_now), 600),
        ("Stays relevant for", duration(idea.relevant_for_hours), 50),
        ("Confidence", f"{idea.confidence.title()}: {plain(idea.confidence_reason)}", 400),
        ("Sources", None, 1024),
    ]
    has_youtube = any(i.youtube for i in ready.items)
    if has_youtube:
        fields.append(("YouTube figures", f"As reported by YouTube <t:{stamp}:R>", 100))
    footer = "Idea and confidence by AI, not YouTube. Check the facts before posting."
    return {
        "title": clip(label + plain(idea.title), 256),
        "color": COLOURS[idea.confidence],
        "fields": [
            {
                "name": name,
                "value": clip(value, limit) if value is not None else _sources(ready.items, limit),
                "inline": False,
            }
            for name, value, limit in fields
        ],
        "footer": {"text": footer},
        "timestamp": ready.created_at.isoformat(),
    }


def webhook_url(secrets: Secrets) -> str:
    url = secrets.discord_webhook_url.get_secret_value() if secrets.discord_webhook_url else ""
    if not url:
        raise ConfigError("No Discord webhook yet. Add DISCORD_WEBHOOK_URL to your .env file.")
    if not WEBHOOK.fullmatch(url):
        raise ConfigError(
            "DISCORD_WEBHOOK_URL doesn't look like a Discord webhook. In Discord, open the "
            "channel's settings, then Integrations, then Webhooks, and copy the webhook URL."
        )
    return url


class Discord:
    def __init__(
        self, url: str, client: httpx.Client, sleep: Callable[[float], None] | None = None
    ):
        self._url = httpx.URL(url).copy_merge_params({"wait": "true"})
        self._client = client
        self._pause = 0.0
        self._sleep_with = sleep

    def _sleep(self, seconds: float) -> None:
        if seconds > 0:
            (self._sleep_with or time.sleep)(seconds)

    def post(self, *, content: str = "", embed: dict[str, Any] | None = None) -> None:
        body: dict[str, Any] = {"allowed_mentions": {"parse": []}}
        if content:
            body["content"] = clip(content, 2000)
        if embed:
            body["embeds"] = [embed]
        for attempt in range(1, 4):
            self._sleep(self._pause)
            self._pause = 0.0
            wait = 2.0**attempt
            try:
                response = self._client.post(self._url, json=body, follow_redirects=False)
            except httpx.HTTPError as exc:
                error = DiscordError(f"Couldn't reach Discord ({type(exc).__name__}).")
            else:
                if response.is_success:
                    self._pause = _pause_after(response.headers)
                    return
                error = _explain(response)
                if response.status_code not in RETRY_STATUSES:
                    raise error
                asked = retry_after(response.headers)
                if asked is not None:
                    wait = asked
            if attempt == 3 or wait > MAX_WAIT:
                raise error
            log.info("%s Trying again in %.0f seconds.", error, wait)
            self._sleep(wait)


def _pause_after(headers: httpx.Headers) -> float:
    """Discord says when the allowance is used up and how long until it refills."""
    if headers.get("X-RateLimit-Remaining") != "0":
        return 0.0
    try:
        return min(max(float(headers.get("X-RateLimit-Reset-After", 0)), 0.0), MAX_WAIT)
    except ValueError:
        return 0.0


def _explain(response: httpx.Response) -> DiscordError:
    if response.status_code in (401, 403, 404):
        return DiscordError(
            "Discord no longer accepts this webhook. Create a new one and update "
            "DISCORD_WEBHOOK_URL in your .env file."
        )
    if response.status_code == 429:
        return DiscordError("Discord is asking us to slow down.")
    return DiscordError(
        redact(f"Discord refused the message (HTTP {response.status_code}). {response.text[:300]}")
    )
