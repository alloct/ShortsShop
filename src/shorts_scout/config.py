"""Loads and checks config.yaml and .env."""

from __future__ import annotations

import os
from datetime import time
from pathlib import Path
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)


class ConfigError(Exception):
    """A problem the user can fix. The message is shown as is."""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")  # catches typos in setting names


class YouTubeSettings(_Section):
    enabled: bool = True
    queries: list[Annotated[str, Field(min_length=1)]] = []
    region: str = Field("US", pattern=r"^[A-Z]{2}$")
    language: str = Field("en", pattern=r"^[a-z]{2}(-[A-Za-z]+)?$")
    lookback_hours: int = Field(48, ge=1, le=168)
    results_per_query: int = Field(25, ge=1, le=50)
    daily_search_budget: int = Field(80, ge=0, le=100)


class Feed(_Section):
    name: str = Field(min_length=1)
    url: str = Field(pattern=r"^https?://")


class RssSettings(_Section):
    enabled: bool = True
    max_age_hours: int = Field(48, ge=1, le=168)
    feeds: list[Feed] = []


class SpikeSettings(_Section):
    min_rise_percent: int = Field(50, ge=10)
    min_extra_players: int = Field(1000, ge=1)
    min_history_days: int = Field(5, ge=3, le=21)


class SteamSettings(_Section):
    enabled: bool = True
    news: bool = True
    news_max_age_hours: int = Field(48, ge=1, le=168)
    spike: SpikeSettings = SpikeSettings()


class TwitchSettings(_Section):
    enabled: bool = False


class DetectSettings(_Section):
    max_candidates: int = Field(12, ge=1, le=12)
    min_score: int = Field(2, ge=0)
    repeat_after_days: int = Field(7, ge=0, le=28)


class Game(_Section):
    name: str = Field(min_length=1)
    aliases: list[Annotated[str, Field(min_length=1)]] = []
    steam_appid: int | None = Field(None, ge=1)
    steam_name: str | None = None  # if the Steam game is only one of a series


class CreatorSettings(_Section):
    """Tells the AI who the ideas are for."""

    format: str = ""
    tone: str = ""
    turnaround_hours: int = Field(24, ge=1, le=336)
    pickiness: Literal["relaxed", "balanced", "strict"] = "balanced"
    footage_available: list[str] = []
    past_hits: list[str] = []
    past_flops: list[str] = []
    avoid: list[str] = []


class AISettings(_Section):
    preset: Literal[
        "openrouter",
        "gemini",
        "openai",
        "groq",
        "mistral",
        "deepseek",
        "ollama",
        "lmstudio",
        "anthropic",
        "custom",
    ] = "openrouter"
    model: str = ""
    fallback_models: list[Annotated[str, Field(min_length=1)]] = []
    adapter: Literal["openai_compatible", "anthropic"] | None = None
    base_url: str | None = Field(None, pattern=r"^https?://[^\s]+$")
    timeout: float = Field(120, ge=5, le=900)
    max_output_tokens: int = Field(8000, ge=500)
    extra_headers: dict[str, str] = {}
    extra_body: dict[str, Any] = {}
    max_requests_per_run: int = Field(4, ge=1, le=20)
    max_requests_per_day: int = Field(40, ge=1)
    share_youtube_with_ai: bool = False


class QuietHours(_Section):
    start: time
    end: time


class DiscordSettings(_Section):
    digest_time: time = time(18, 0)
    urgent_within_hours: int = Field(48, ge=1, le=168)
    quiet_hours: QuietHours | None = None
    alert_after_failures: int = Field(3, ge=1, le=50)


class Config(_Section):
    accepted_terms: bool = False
    timezone: str = "UTC"
    run_every_hours: int = Field(3, ge=1, le=24)
    my_games: list[Annotated[str, Field(min_length=1)]] = []
    youtube: YouTubeSettings = YouTubeSettings()
    rss: RssSettings = RssSettings()
    steam: SteamSettings = SteamSettings()
    twitch: TwitchSettings = TwitchSettings()
    detect: DetectSettings = DetectSettings()
    creator: CreatorSettings = CreatorSettings()
    ai: AISettings = AISettings()
    discord: DiscordSettings = DiscordSettings()
    retention_days: int = Field(28, ge=1, le=29)
    known_games: list[Game] = []

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (KeyError, ValueError, OSError):
            raise ValueError(
                f'"{value}" is not a known timezone. Use a name like America/New_York'
            ) from None
        return value

    @model_validator(mode="before")
    @classmethod
    def _empty_sections(cls, data: Any) -> Any:
        """A section with every line commented out reads as nothing. Use its defaults."""
        return {k: v for k, v in data.items() if v is not None} if isinstance(data, dict) else data


class Secrets(BaseModel):
    youtube_api_key: SecretStr | None = None
    ai_api_key: SecretStr | None = None
    discord_webhook_url: SecretStr | None = None
    twitch_client_id: SecretStr | None = None
    twitch_client_secret: SecretStr | None = None

    def values(self) -> list[str]:
        return [v.get_secret_value() for v in self.__dict__.values() if v]


def config_dir() -> Path:
    return Path(os.environ.get("SHORTS_SCOUT_CONFIG_DIR", "config"))


def data_dir() -> Path:
    return Path(os.environ.get("SHORTS_SCOUT_DATA_DIR", "data"))


def load_config(path: Path) -> Config:
    if not path.exists():
        raise ConfigError(
            f"I can't find {path}. Run setup first, or copy config.example.yaml to config.yaml in "
            "that folder and edit it."
        )
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path} isn't valid YAML. Check the indentation. {exc}") from exc
    try:
        return Config.model_validate(raw)
    except ValidationError as exc:
        problems = "\n".join(
            f"  - {'.'.join(map(str, e['loc'])) or 'file'}: {e['msg']}" for e in exc.errors()
        )
        raise ConfigError(f"{path} has settings I can't use:\n{problems}") from exc


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name.strip()] = value
    return values


def load_secrets(path: Path) -> Secrets:
    """Real environment variables win over the .env file."""
    values = read_env_file(path) | {k: v for k, v in os.environ.items() if v}
    return Secrets(**{name: values.get(name.upper()) or None for name in Secrets.model_fields})
