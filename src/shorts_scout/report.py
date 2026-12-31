"""Plain-text output for the terminal."""

from __future__ import annotations

import re

from shorts_scout.discord import build_embed
from shorts_scout.models import Item, ReadyIdea, RunResult


def _item_lines(item: Item) -> list[str]:
    lines = [f"     - [{item.publisher}] {item.title}"]
    if item.youtube:
        info = item.youtube
        figures = [f"channel: {info.channel}", f"{info.duration_seconds}s"]
        if info.view_count is not None:
            figures.append(f"views: {info.view_count}")
        if info.like_count is not None:
            figures.append(f"likes: {info.like_count}")
        lines.append(f"       YouTube data (likely Short): {', '.join(figures)}")
    lines.append(f"       {item.url}")
    return lines


def _idea_lines(ready: ReadyIdea) -> list[str]:
    """Show the real Discord message, minus its formatting marks."""

    def readable(text: str) -> str:
        text = re.sub(r"<t:\d+:R>", "at the time of this run", text)
        return re.sub(r"\\(.)", r"\1", text)

    embed = build_embed(ready)
    lines = ["", f"  === {readable(embed['title'])} ==="]
    for field in embed["fields"]:
        lines.append(f"  {field['name']}")
        lines += [f"    {line}" for line in readable(field["value"]).splitlines()]
    return [*lines, f"  ({embed['footer']['text']})"]


def render(result: RunResult) -> str:
    lines = ["SOURCES"]
    if not result.reports:
        lines.append("  None are switched on. Check config.yaml.")
    for report in result.reports:
        state = f"{report.item_count} items" if report.ok else "FAILED"
        lines.append(f"  {report.name}: {state}")
        lines += [f"    ! {m}" for m in report.messages]
    lines += ["", f"CANDIDATES ({len(result.candidates)})"]
    if not result.candidates:
        lines.append("  Nothing stood out this time. That's normal.")
    for c in result.candidates:
        lines += ["", f"  {c.id}. {c.label}  (score {c.score})"]
        lines.append(f"     Why: {'; '.join(c.reasons)}")
        for item in c.items:
            lines += _item_lines(item)
        lines += [f"     (only shown here) {note}" for note in c.local_notes]
    if any(i.youtube for c in result.candidates for i in c.items):
        lines += [
            "",
            "Scores are made by shorts-scout, not YouTube, and don't use YouTube figures.",
        ]
    lines += ["", f"IDEAS ({len(result.ideas)})", f"  {result.ai_note}"]
    if result.ai_ok and not result.ideas:
        lines.append("  Nothing was good enough this time. That's normal.")
    for ready in result.ideas:
        lines += _idea_lines(ready)
    return "\n".join(lines)
