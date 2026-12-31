"""Loads and checks config.yaml and .env."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError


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


class DetectSettings(_Section):
    max_candidates: int = Field(12, ge=1, le=12)
    min_score: int = Field(2, ge=0)
    repeat_after_days: int = Field(7, ge=0, le=28)


class Game(_Section):
    name: str = Field(min_length=1)
    aliases: list[Annotated[str, Field(min_length=1)]] = []


class Config(_Section):
    my_games: list[Annotated[str, Field(min_length=1)]] = []
    youtube: YouTubeSettings = YouTubeSettings()
    rss: RssSettings = RssSettings()
    detect: DetectSettings = DetectSettings()
    retention_days: int = Field(28, ge=1, le=29)
    known_games: list[Game] = []


class Secrets(BaseModel):
    youtube_api_key: SecretStr | None = None


def config_dir() -> Path:
    return Path(os.environ.get("SHORTS_SCOUT_CONFIG_DIR", "config"))


def data_dir() -> Path:
    return Path(os.environ.get("SHORTS_SCOUT_DATA_DIR", "data"))


def load_config(path: Path) -> Config:
    if not path.exists():
        raise ConfigError(
            f"I can't find {path}. Copy config.example.yaml to config.yaml in that folder, "
            "then edit it."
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
    return Secrets(youtube_api_key=values.get("YOUTUBE_API_KEY") or None)
