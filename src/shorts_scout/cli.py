"""Finds timely gaming Shorts ideas and posts the best ones to Discord."""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx

from shorts_scout import __version__
from shorts_scout.ai import ADAPTERS
from shorts_scout.ai.client import AIClient
from shorts_scout.ai.presets import resolve
from shorts_scout.config import (
    Config,
    ConfigError,
    Secrets,
    config_dir,
    data_dir,
    load_config,
    load_secrets,
)
from shorts_scout.deliver import deliver, record
from shorts_scout.demo import run_demo
from shorts_scout.discord import Discord, DiscordError, webhook_url
from shorts_scout.doctor import run_doctor
from shorts_scout.http import make_client
from shorts_scout.logs import hide, redact, setup_logging
from shorts_scout.models import RunResult
from shorts_scout.pipeline import run_pipeline
from shorts_scout.report import render
from shorts_scout.scheduler import run_forever
from shorts_scout.setup_wizard import Cancelled, Wizard
from shorts_scout.sources import ALL_SOURCES
from shorts_scout.sources.base import Context
from shorts_scout.storage import Storage

log = logging.getLogger(__name__)


class App:
    """The user's settings plus open storage and network connections."""

    def __init__(self, config: Config, secrets: Secrets, storage: Storage, client: httpx.Client):
        self.config, self.secrets = config, secrets
        self.storage, self.client = storage, client

    def scout(self, now: datetime) -> RunResult:
        ai_settings = self.config.ai
        endpoint = resolve(ai_settings, self.secrets)
        ai = AIClient(
            ADAPTERS[endpoint.adapter],
            endpoint,
            self.storage,
            self.client,
            now,
            max_per_run=ai_settings.max_requests_per_run,
            max_per_day=ai_settings.max_requests_per_day,
        )
        prompt = load_prompt(config_dir() / "judge_prompt.md")
        ctx = Context(self.config, self.secrets, self.storage, self.client, now, ai, prompt)
        return run_pipeline(ctx, ALL_SOURCES)

    def scout_and_save(self, now: datetime) -> RunResult:
        result = self.scout(now)
        record(result, self.config, self.storage)
        log.info(
            "Run finished: %d candidates, %d ideas. %s",
            len(result.candidates),
            len(result.ideas),
            result.ai_note,
        )
        return result


def load_prompt(path: Path) -> str:
    text = path.read_text(encoding="utf-8").strip() if path.exists() else ""
    if not text:
        raise ConfigError(f"{path} is missing or empty. Restore it from the original download.")
    return text


@contextmanager
def open_app(check_ai: bool = True) -> Iterator[App]:
    config = load_config(config_dir() / "config.yaml")
    if not config.accepted_terms:
        raise ConfigError(
            "Please read PRIVACY.md and the YouTube Terms of Service "
            "(https://www.youtube.com/t/terms). If you agree, run setup, or set accepted_terms "
            "to true in config.yaml."
        )
    secrets = load_secrets(config_dir() / ".env")
    hide(*secrets.values(), *config.ai.extra_headers.values())
    if check_ai:  # report AI settings problems before using any quota
        resolve(config.ai, secrets)
    load_prompt(config_dir() / "judge_prompt.md")
    storage = Storage(data_dir() / "shorts-scout.db")
    try:
        with make_client() as client:
            yield App(config, secrets, storage, client)
    finally:
        storage.close()


def cmd_demo(_: argparse.Namespace) -> int:
    logging.getLogger().setLevel(logging.ERROR)
    print("DEMO: everything below is made up. No keys or internet used.\n")
    print(render(run_demo()))
    return 0


def cmd_run_once(args: argparse.Namespace) -> int:
    with open_app() as app:
        now = datetime.now(UTC)
        if args.dry_run:
            result = app.scout(now)
            print("DRY RUN: nothing was posted. This did use real API quota.\n")
            print(redact(render(result)))
        else:
            discord = Discord(webhook_url(app.secrets), app.client)
            result = app.scout_and_save(now)
            print(redact(render(result)))
            posted = deliver(app.config, app.storage, discord, now)
            print(
                f"\nPosted {posted} to Discord. Other ideas wait for the daily digest, "
                "which needs the app to be running."
            )
    # Fail only if nothing worked at all.
    return 0 if any(r.ok for r in result.reports) and result.ai_ok is not False else 1


def cmd_doctor(_: argparse.Namespace) -> int:
    logging.getLogger().setLevel(logging.ERROR)  # the report already covers it
    with open_app(check_ai=False) as app:
        return 1 if run_doctor(app.config, app.secrets, app.storage, app.client) else 0


def cmd_setup(_: argparse.Namespace) -> int:
    logging.getLogger().setLevel(logging.ERROR)
    if not sys.stdin.isatty():
        raise ConfigError("Setup asks questions, so run it in a terminal window.")
    folder = config_dir()
    if not os.access(folder, os.W_OK):
        raise ConfigError(
            f'I can\'t write to {folder}. On Linux, see "Permission denied" in the README.'
        )
    storage = Storage(data_dir() / "shorts-scout.db")
    try:
        with make_client() as client:
            Wizard(folder, storage, client).run()
    except (Cancelled, KeyboardInterrupt, EOFError) as exc:
        print(f"\n{exc if isinstance(exc, Cancelled) else 'Stopped. Nothing was saved.'}")
        return 1
    finally:
        storage.close()
    return 0


def cmd_run(_: argparse.Namespace) -> int:
    with open_app() as app:
        discord = Discord(webhook_url(app.secrets), app.client)
        run_forever(
            app.storage,
            app.config.run_every_hours,
            app.scout_and_save,
            lambda now: deliver(app.config, app.storage, discord, now),
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="shorts-scout", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("-v", "--verbose", action="store_true", help="show more log detail")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("setup", help="answer questions to set everything up")
    setup.set_defaults(func=cmd_setup)
    doctor = commands.add_parser("doctor", help="check keys, quota, sources, AI and Discord")
    doctor.set_defaults(func=cmd_doctor)
    demo = commands.add_parser("demo", help="try it with fake data, no keys needed")
    demo.set_defaults(func=cmd_demo)
    once = commands.add_parser("run-once", help="do one run now")
    once.add_argument("--dry-run", action="store_true", help="print results, post nothing")
    once.set_defaults(func=cmd_run_once)
    run = commands.add_parser("run", help="keep running on a schedule")
    run.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows terminals may not default to UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    setup_logging(args.verbose)
    try:
        return args.func(args)
    except (ConfigError, DiscordError) as exc:
        print(redact(str(exc)), file=sys.stderr)
        return 2
    except (OSError, sqlite3.Error) as exc:
        print(redact(f"Couldn't read or write a file: {exc}"), file=sys.stderr)
        return 1
