"""Small HTTP helper: retries, Retry-After, size limit and safe error messages."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from shorts_scout import __version__

log = logging.getLogger(__name__)

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_BYTES = 5_000_000
MAX_WAIT = 60.0


class FetchError(Exception):
    """A request failed. The message never contains the URL, which may hold a secret."""

    def __init__(self, message: str, status: int | None = None, body: bytes = b""):
        super().__init__(message)
        self.status = status
        self.body = body


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        transport=transport,
        timeout=20.0,
        follow_redirects=True,
        headers={"User-Agent": f"shorts-scout/{__version__}"},
    )


def retry_after(headers: Mapping[str, str]) -> float | None:
    value = headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def fetch(
    client: httpx.Client,
    url: str,
    *,
    label: str,
    params: Mapping[str, str | int] | None = None,
    headers: Mapping[str, str] | None = None,
    form: Mapping[str, str] | None = None,
    attempts: int = 3,
    before_attempt: Callable[[], None] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> bytes:
    """GET a URL, or POST if `form` is given.

    `before_attempt` runs before every try, so quotas count retries too.
    """
    for attempt in range(1, attempts + 1):
        if before_attempt:
            before_attempt()
        wait = 2.0**attempt
        try:
            with client.stream(
                "GET" if form is None else "POST",
                url,
                params=params,
                headers=headers,
                data=form,
                follow_redirects=headers is None and form is None,  # keep keys at one address
            ) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise FetchError(f"{label}: the response was too large")
                if response.is_success:
                    return bytes(body)
                error = FetchError(
                    f"{label}: HTTP {response.status_code}", response.status_code, bytes(body)
                )
                if response.status_code not in RETRY_STATUSES:
                    raise error
                asked = retry_after(response.headers)
                if asked is not None:
                    if asked > MAX_WAIT:
                        raise error  # too long to hold up the run; try again next time
                    wait = asked
        except httpx.HTTPError as exc:
            error = FetchError(f"{label}: connection problem ({type(exc).__name__})")
        if attempt == attempts:
            raise error
        log.info("%s. Trying again in %.0f seconds.", error, wait)
        (sleep or time.sleep)(wait)
    raise AssertionError("unreachable")
