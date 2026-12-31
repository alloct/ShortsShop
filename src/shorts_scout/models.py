"""Data passed between the pipeline stages."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field

# Control and text-direction characters. Collected text is untrusted, and these
# could tamper with a terminal, a log file or the way a title reads.
_UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b\u202a-\u202e\u2066-\u2069]+")


def clean_text(value: str) -> str:
    return " ".join(_UNSAFE.sub(" ", value).split())


def _http_url(value: str) -> str:
    if not re.match(r"https?://[^\s<>\"]+$", value):
        raise ValueError("not an http(s) link")
    return value


CleanText = Annotated[str, AfterValidator(clean_text), Field(min_length=1)]


class YouTubeInfo(BaseModel):
    """Figures are kept as the exact strings YouTube returned. Never compute with them."""

    channel: CleanText
    duration_seconds: int
    view_count: str | None = None
    like_count: str | None = None


class Item(BaseModel):
    """One thing a source found: a video or a news story."""

    key: str  # stable and unique, e.g. "youtube:VIDEO_ID"
    source: str  # plugin name
    publisher: CleanText  # who said it; used to judge independence
    title: CleanText
    url: Annotated[str, AfterValidator(_http_url)]
    published_at: AwareDatetime
    youtube: YouTubeInfo | None = None


class Candidate(BaseModel):
    """A group of items about the same game or story."""

    id: str
    label: str
    game: str | None
    score: int
    reasons: list[str]
    items: list[Item]


class SourceReport(BaseModel):
    name: str
    ok: bool
    item_count: int = 0
    messages: list[str] = []


class RunResult(BaseModel):
    started_at: datetime
    reports: list[SourceReport]
    candidates: list[Candidate]
