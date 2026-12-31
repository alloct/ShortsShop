"""What's busy on Twitch right now. Optional and off by default.

Twitch's developer agreement restricts storing and sharing its data. So this source returns only
local notes: they nudge the ranking and show in your terminal, but are never saved, sent to the
AI or posted to Discord.
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta

from shorts_scout.detect import GameMatcher
from shorts_scout.http import FetchError, fetch
from shorts_scout.logs import hide
from shorts_scout.models import LocalNote, clean_text
from shorts_scout.sources.base import Collected, Context, SourceError

log = logging.getLogger(__name__)

TOKEN = "https://id.twitch.tv/oauth2/token"  # noqa: S105 - an address, not a secret
API = "https://api.twitch.tv/helix"
BUSY = 20  # a game this high in Twitch's own ranking gets a small boost


class TwitchSource:
    name = "twitch"

    def enabled(self, ctx: Context) -> bool:
        if not ctx.config.twitch.enabled:
            return False
        if not (ctx.secrets.twitch_client_id and ctx.secrets.twitch_client_secret):
            log.info("Twitch is on but has no credentials, so it was skipped")
            return False
        return True

    def collect(self, ctx: Context) -> Collected:
        try:
            headers = self._sign_in(ctx)
            top = self._get(ctx, "games/top", {"first": 100}, headers)
            return Collected(notes=self._notes(ctx, top, headers))
        except FetchError as exc:
            if exc.status == 401:
                raise SourceError("Twitch rejected its access token.") from None
            raise SourceError(str(exc)) from None

    def _sign_in(self, ctx: Context) -> dict[str, str]:
        client_id = ctx.secrets.twitch_client_id.get_secret_value()
        form = {
            "client_id": client_id,
            "client_secret": ctx.secrets.twitch_client_secret.get_secret_value(),
            "grant_type": "client_credentials",
        }
        try:
            body = fetch(ctx.client, TOKEN, label="Twitch sign-in", form=form)
            token = json.loads(body)["access_token"]
        except FetchError as exc:
            if exc.status in (400, 401, 403):
                raise SourceError(
                    "Twitch rejected the credentials. Check TWITCH_CLIENT_ID and "
                    "TWITCH_CLIENT_SECRET in your .env file."
                ) from None
            raise
        except (ValueError, KeyError, TypeError):
            raise SourceError("Twitch sign-in sent an unreadable response") from None
        hide(token)
        return {"Authorization": f"Bearer {token}", "Client-Id": client_id}

    def _get(self, ctx: Context, path: str, params: dict, headers: dict) -> list[dict]:
        body = fetch(ctx.client, f"{API}/{path}", label="Twitch", params=params, headers=headers)
        try:
            rows = json.loads(body)["data"]
        except (ValueError, KeyError, TypeError):
            raise FetchError("Twitch: unreadable response") from None
        return [r for r in rows if isinstance(r, dict)]

    def _notes(self, ctx: Context, top: list[dict], headers: dict) -> list[LocalNote]:
        matcher = GameMatcher(ctx.config)
        notes: dict[str, LocalNote] = {}
        for rank, entry in enumerate(top, start=1):
            game = matcher.find(entry.get("name", ""))
            mine = game in matcher.mine
            if not game or game in notes or not (mine or rank <= BUSY):
                continue
            streams = self._get(ctx, "streams", {"game_id": entry["id"], "first": 100}, headers)
            viewers = sum(s.get("viewer_count", 0) for s in streams)
            lines = [
                f"Twitch: number {rank} by viewers, {viewers:,} in the top {len(streams)} streams"
            ]
            if mine:
                since = (ctx.now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
                clips = self._get(
                    ctx,
                    "clips",
                    {"game_id": entry["id"], "started_at": since, "first": 3},
                    headers,
                )
                lines += [
                    f"Twitch clip, {c.get('view_count', 0):,} views: "
                    f"{clean_text(str(c.get('title', '')))} {clean_text(str(c.get('url', '')))}"
                    for c in clips
                ]
            notes[game] = LocalNote(game=game, lines=lines, boost=1 if rank <= BUSY else 0)
        return list(notes.values())
