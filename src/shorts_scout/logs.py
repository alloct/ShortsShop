"""Logging that removes secrets, including from tracebacks."""

from __future__ import annotations

import logging
import re
import sys

_PATTERNS = [
    (
        re.compile(r"(?i)(https?://[^\s/]*discord(?:app)?\.com/api/(?:v\d+/)?webhooks/)[^\s\"']+"),
        r"\1[hidden]",
    ),
    (
        re.compile(r"(?i)([?&](?:key|api_key|token|access_token|client_secret)=)[^&\s\"']+"),
        r"\1[hidden]",
    ),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1[hidden]"),
]
_known: set[str] = set()


def hide(*secrets: str | None) -> None:
    """Register secret values so they never appear in output."""
    _known.update(s for s in secrets if s and len(s) >= 6)


def redact(text: str) -> str:
    for secret in sorted(_known, key=len, reverse=True):
        text = text.replace(secret, "[hidden]")
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(verbose: bool = False) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    # These log full request URLs.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
