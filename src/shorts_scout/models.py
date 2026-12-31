"""Data passed between the pipeline stages."""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, model_validator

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


class Kind(StrEnum):
    HEADLINE = "headline"
    OFFICIAL = "official game news"
    PLAYERS = "player count"
    VIDEO = "video title"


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
    kind: Kind = Kind.HEADLINE
    game: str | None = None  # set when the source knows it, else found from the title
    publisher: CleanText  # who said it; used to judge independence
    title: CleanText
    url: Annotated[str, AfterValidator(_http_url)]
    published_at: AwareDatetime
    youtube: YouTubeInfo | None = None

    @property
    def is_story(self) -> bool:
        return self.kind in (Kind.HEADLINE, Kind.OFFICIAL)


class LocalNote(BaseModel):
    """Something about a game that may only be used on this computer.

    Notes can nudge the ranking and appear in the terminal. They are never saved, sent to the AI
    or posted.
    """

    game: str
    lines: list[str]
    boost: int = 0


class Candidate(BaseModel):
    """A group of items about the same game or story."""

    id: str
    label: str
    game: str | None
    score: int
    reasons: list[str]
    items: list[Item]
    local_notes: list[str] = []


_LINK = re.compile(
    r"(?:https?|ftp)://\S+|\bwww\.\S+|\b(?:[a-z0-9-]+\.)+[a-z]{2,}/\S*|\bdiscord\.gg\b\S*", re.I
)


def _ai_text(value: str) -> str:
    """Links always come from our own data, so any the AI wrote are removed."""
    return clean_text(_LINK.sub("[link removed]", value))


AIText = Annotated[str, AfterValidator(_ai_text)]


class Beat(BaseModel):
    start_second: int
    end_second: int
    action: AIText


class Idea(BaseModel):
    """What the AI returns. Descriptions are sent to it as part of the schema."""

    title: AIText = Field(description="Working title for the Short")
    is_rumour: bool = Field(description="True if any source is a rumour, leak or unconfirmed")
    hook_line: AIText = Field(description="Words spoken in the first two seconds")
    hook_visual: AIText = Field(description="What is on screen in the first two seconds")
    beats: list[Beat] = Field(description="Outline from second 0, ending at second 20 to 30")
    footage_needed: list[AIText] = Field(description="Clips to record or find")
    why_now: AIText = Field(description="Why this is timely, using only the supplied sources")
    relevant_for_hours: int = Field(description="Whole hours from now until this feels old")
    confidence: Literal["low", "medium", "high"]
    confidence_reason: AIText = Field(description="One short sentence")
    to_check: list[AIText] = Field([], description="Unproven claims to verify before filming")
    source_ids: list[str] = Field([], description="IDs of only the items this idea is about")

    @model_validator(mode="after")
    def _rules(self) -> Idea:
        for name in ("title", "hook_line", "hook_visual", "why_now", "confidence_reason"):
            if not getattr(self, name):
                raise ValueError(f"{name} is empty")
        if not 1 <= self.relevant_for_hours <= 720:
            raise ValueError("relevant_for_hours must be between 1 and 720")
        previous = 0
        for beat in self.beats:
            if beat.start_second < previous or beat.end_second <= beat.start_second:
                raise ValueError("beats must be in order and must not overlap")
            previous = beat.end_second
        if not 20 <= previous <= 30:
            raise ValueError("beats must end between second 20 and second 30")
        return self


class Verdict(BaseModel):
    ideas: list[Idea] = Field(description="Up to 3 ideas, best first")
    no_idea_reason: AIText = Field("", description="If ideas is empty, one sentence on why")

    @model_validator(mode="after")
    def _at_most_three(self) -> Verdict:
        if len(self.ideas) > 3:
            raise ValueError("return at most 3 ideas")
        return self


class ReadyIdea(BaseModel):
    """An accepted idea with the source items our own code attached."""

    idea: Idea
    items: list[Item]
    model: str
    created_at: AwareDatetime


class SourceReport(BaseModel):
    name: str
    ok: bool
    item_count: int = 0
    messages: list[str] = []


class RunResult(BaseModel):
    started_at: datetime
    reports: list[SourceReport]
    candidates: list[Candidate]
    ideas: list[ReadyIdea] = []
    ai_note: str = ""
    ai_ok: bool | None = None  # None means the AI wasn't needed
