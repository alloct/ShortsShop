"""One full run: purge, collect, detect, judge. Posting happens separately."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import timedelta

from shorts_scout.detect import find_candidates
from shorts_scout.judge import judge
from shorts_scout.logs import redact
from shorts_scout.models import Item, LocalNote, RunResult, SourceReport
from shorts_scout.sources.base import Context, Source, SourceError

log = logging.getLogger(__name__)


def collect(
    ctx: Context, sources: Sequence[Source]
) -> tuple[list[Item], list[LocalNote], list[SourceReport]]:
    items: list[Item] = []
    notes: list[LocalNote] = []
    reports = []
    for source in sources:
        if not source.enabled(ctx):
            continue
        try:
            found = source.collect(ctx)
        except SourceError as exc:
            message = redact(str(exc))
            log.warning("Source %s failed: %s", source.name, message)
            reports.append(SourceReport(name=source.name, ok=False, messages=[message]))
        except Exception as exc:  # one broken source must never stop the run
            log.exception("Source %s failed unexpectedly", source.name)
            message = f"Unexpected problem ({type(exc).__name__}). See the log."
            reports.append(SourceReport(name=source.name, ok=False, messages=[message]))
        else:
            items += found.items
            notes += found.notes
            reports.append(
                SourceReport(
                    name=source.name,
                    ok=True,
                    item_count=len(found.items) + len(found.notes),
                    messages=[redact(m) for m in found.messages],
                )
            )
    return items, notes, reports


def run_pipeline(ctx: Context, sources: Sequence[Source]) -> RunResult:
    removed = ctx.storage.purge(ctx.now, ctx.config.retention_days)
    if removed:
        log.info("Deleted %d stored items older than %d days", removed, ctx.config.retention_days)
    items, notes, reports = collect(ctx, sources)
    ctx.storage.save_items(items, ctx.now)
    since = ctx.now - timedelta(days=ctx.config.detect.repeat_after_days)
    candidates = find_candidates(items, ctx.storage.sent_since(since), ctx.config, ctx.now, notes)
    result = RunResult(started_at=ctx.now, reports=reports, candidates=candidates)
    if ctx.ai is None:
        return result.model_copy(update={"ai_note": "The AI isn't set up, so there are no ideas."})
    return judge(ctx, result)
