"""Asks the AI to pick ideas, then checks its answer against rules it can't talk its way past."""

from __future__ import annotations

import json
import logging
from typing import Any

from shorts_scout.ai.base import AIError
from shorts_scout.ai.client import CapReached
from shorts_scout.config import Config
from shorts_scout.models import Candidate, Item, ReadyIdea, RunResult, Verdict
from shorts_scout.sources.base import Context

log = logging.getLogger(__name__)


def shareable(candidates: list[Candidate], config: Config) -> list[Candidate]:
    """Remove YouTube data unless the user agreed to send it to their AI provider."""
    if config.ai.share_youtube_with_ai:
        return candidates
    trimmed = [
        c.model_copy(update={"items": [i for i in c.items if i.source != "youtube"]})
        for c in candidates
    ]
    return [c for c in trimmed if c.items]


def _item_ids(candidates: list[Candidate]) -> dict[str, Item]:
    return {f"{c.id}.{n}": i for c in candidates for n, i in enumerate(c.items, 1)}


def _describe(item_id: str, item: Item) -> dict[str, str]:
    # YouTube figures and channel names are never sent.
    return {
        "id": item_id,
        "source": item.publisher,
        "kind": item.kind.value,
        "title": item.title,
        "published": item.published_at.isoformat(timespec="minutes"),
    }


def build_message(ctx: Context, candidates: list[Candidate]) -> str:
    config = ctx.config
    data: dict[str, Any] = {
        "now": ctx.now.isoformat(timespec="minutes"),
        "creator": {"games": config.my_games} | config.creator.model_dump(),
        "candidates": [
            {"game": c.game, "items": [_describe(*pair) for pair in _item_ids([c]).items()]}
            for c in candidates
        ],
    }
    return json.dumps(data, ensure_ascii=False, indent=1)


def judge(ctx: Context, result: RunResult) -> RunResult:
    """Return the result with ideas added. AI trouble is reported, never raised."""
    if not result.candidates:
        return result.model_copy(update={"ai_note": "Nothing qualified, so the AI wasn't asked."})
    candidates = shareable(result.candidates, ctx.config)
    if not candidates:
        note = (
            "The only finds were YouTube videos, and sharing those with the AI is off "
            "(ai.share_youtube_with_ai), so the AI wasn't asked."
        )
        return result.model_copy(update={"ai_note": note})

    sent = _item_ids(candidates)

    def known_ids_only(verdict: Verdict) -> None:
        for idea in verdict.ideas:
            if not idea.source_ids or not set(idea.source_ids) <= sent.keys():
                raise ValueError('source_ids must list item IDs you were given, such as "c1.2"')

    try:
        answer = ctx.ai.ask(
            ctx.judge_prompt, build_message(ctx, candidates), Verdict, known_ids_only
        )
    except AIError as exc:
        log.warning("No ideas this run. %s", exc)
        # A full day's allowance being used is a limit doing its job, not a fault.
        ok = None if isinstance(exc, CapReached) and exc.daily else False
        return result.model_copy(update={"ai_note": str(exc), "ai_ok": ok})

    # Links come from our own items. The AI only says which ones it used.
    ideas, too_late = [], 0
    for idea in answer.value.ideas:
        if idea.relevant_for_hours < ctx.config.creator.turnaround_hours:
            too_late += 1
            continue
        items = {sent[source_id].key: sent[source_id] for source_id in idea.source_ids}
        ideas.append(
            ReadyIdea(idea=idea, items=list(items.values()), model=answer.model, created_at=ctx.now)
        )
    notes = [
        f"{answer.model} saw {len(candidates)} of {len(result.candidates)} candidates and "
        f"answered using {answer.level.value}."
    ]
    if len(candidates) < len(result.candidates):
        notes.append("The rest were only YouTube videos (ai.share_youtube_with_ai is off).")
    if too_late:
        hours = ctx.config.creator.turnaround_hours
        notes.append(
            f"Dropped {too_late} that would be out of date within your turnaround time of "
            f"{hours} hours (creator.turnaround_hours)."
        )
    if not answer.value.ideas:
        reason = answer.value.no_idea_reason or "It gave no reason."
        notes.append(f"It found nothing good enough: {reason}")
    note = " ".join(notes)
    return result.model_copy(update={"ideas": ideas, "ai_note": note, "ai_ok": True})
