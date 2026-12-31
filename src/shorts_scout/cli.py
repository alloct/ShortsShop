"""Command line entry point."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import UTC, datetime

from shorts_scout import __version__
from shorts_scout.config import ConfigError, config_dir, data_dir, load_config, load_secrets
from shorts_scout.demo import run_demo
from shorts_scout.http import make_client
from shorts_scout.logs import hide, redact, setup_logging
from shorts_scout.pipeline import run_pipeline
from shorts_scout.report import render
from shorts_scout.sources import ALL_SOURCES
from shorts_scout.sources.base import Context
from shorts_scout.storage import Storage


def cmd_demo(_: argparse.Namespace) -> int:
    print("DEMO: everything below is made up. No keys or internet used.\n")
    print(render(run_demo()))
    return 0


def cmd_run_once(args: argparse.Namespace) -> int:
    if not args.dry_run:
        raise ConfigError("Posting to Discord isn't built yet. Use: run-once --dry-run")
    config = load_config(config_dir() / "config.yaml")
    secrets = load_secrets(config_dir() / ".env")
    if secrets.youtube_api_key:
        hide(secrets.youtube_api_key.get_secret_value())
    storage = Storage(data_dir() / "shorts-scout.db")
    try:
        with make_client() as client:
            ctx = Context(config, secrets, storage, client, datetime.now(UTC))
            result = run_pipeline(ctx, ALL_SOURCES)
    finally:
        storage.close()
    print("DRY RUN: nothing was posted. This did use real API quota.\n")
    print(redact(render(result)))
    # Fail only if nothing worked at all.
    return 0 if any(r.ok for r in result.reports) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="shorts-scout", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("-v", "--verbose", action="store_true", help="show more log detail")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="try it with fake data, no keys needed")
    demo.set_defaults(func=cmd_demo)
    once = commands.add_parser("run-once", help="do one run now")
    once.add_argument("--dry-run", action="store_true", help="print results, post nothing")
    once.set_defaults(func=cmd_run_once)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows terminals may not default to UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    setup_logging(args.verbose)
    try:
        return args.func(args)
    except ConfigError as exc:
        print(redact(str(exc)), file=sys.stderr)
        return 2
    except (OSError, sqlite3.Error) as exc:
        print(redact(f"Couldn't read or write a file: {exc}"), file=sys.stderr)
        return 1
