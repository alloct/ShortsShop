"""Changes values in config.yaml and .env while keeping the comments."""

from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path
from typing import Any

import yaml


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_content(line: str) -> bool:
    return bool(line.strip()) and not line.lstrip().startswith("#")


def _block_end(lines: list[str], start: int, indent: int, limit: int) -> int:
    """First line after the value that starts at `start`."""
    end = start + 1
    for number in range(start + 1, limit):
        line = lines[number]
        if not _is_content(line):
            continue
        deeper = _indent(line) > indent
        list_at_same_level = _indent(line) == indent and line.lstrip().startswith("- ")
        if not (deeper or list_at_same_level):
            break
        end = number + 1
    return end


def _find(lines: list[str], key: str, indent: int, start: int, end: int) -> int | None:
    pattern = re.compile(rf"^ {{{indent}}}{re.escape(key)}:(\s|$)")
    return next((n for n in range(start, end) if pattern.match(lines[n])), None)


def set_yaml(text: str, path: str, value: Any) -> str:
    """Set "section.key" or "key" to a value. The rest of the file is left as it was."""
    lines = text.splitlines()
    *parents, key = path.split(".")
    start, end, indent = 0, len(lines), 0
    for parent in parents:
        at = _find(lines, parent, indent, start, end)
        if at is None:
            lines[end:end] = [f"{' ' * indent}{parent}:"]
            at = end
            end += 1
        # Include trailing comments, so new keys can go right under the section name.
        start, end = at + 1, max(_block_end(lines, at, indent, end), at + 1)
        indent += 2
    rendered = json.dumps(value, ensure_ascii=False)  # JSON is valid YAML
    new_line = f"{' ' * indent}{key}: {rendered}"
    at = _find(lines, key, indent, start, end)
    if at is None:
        lines.insert(end if not parents else start, new_line)
    else:
        comment = re.search(r"\s+#.*$", lines[at])
        stop = _block_end(lines, at, indent, end)
        lines[at:stop] = [new_line + (comment.group(0) if comment else "")]
    result = "\n".join(lines) + "\n"

    found = yaml.safe_load(result)
    for part in path.split("."):
        found = found[part]
    if found != value:
        raise ValueError(f"could not update {path}")
    return result


def set_env(text: str, name: str, value: str) -> str:
    if re.search(r"[\r\n]", value):
        raise ValueError(f"{name} must be a single line")
    line = f"{name}={value}"
    pattern = re.compile(rf"^{re.escape(name)}\s*=.*$", re.M)
    if pattern.search(text):
        return pattern.sub(lambda _: line, text, count=1)
    return f"{text.rstrip()}\n{line}\n"


def save(path: Path, text: str, private: bool = False) -> None:
    """Write in one step, so an interruption can't leave half a file."""
    temporary = path.with_name(path.name + ".new")
    temporary.unlink(missing_ok=True)
    mode = 0o600 if private else 0o644
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)
    if path.exists():
        with contextlib.suppress(OSError):
            os.chmod(temporary, 0o600 if private else path.stat().st_mode & 0o777)
    os.replace(temporary, path)
