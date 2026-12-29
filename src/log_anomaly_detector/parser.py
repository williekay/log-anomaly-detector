"""Parse log lines into structured events, streaming-friendly.

Supported shapes, in order:
  1. JSON lines: {"ts": "...", "level": "ERROR", "service": "api", "msg": "..."}
  2. Plain:      2026-12-01T10:00:00Z ERROR api request failed id=123

Unparseable lines are counted, not raised on: a detector that crashes on the
one weird line in a million-line file is worse than one that skips it and
tells you how many it skipped.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Iterator

LEVELS = {"DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRITICAL", "FATAL"}
ERROR_LEVELS = {"ERROR", "CRITICAL", "FATAL"}

_PLAIN_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
    r"\s+(?P<level>[A-Z]+)\s+(?P<service>[\w.\-]+)\s+(?P<message>.*)$"
)


@dataclass(frozen=True)
class Event:
    timestamp: datetime
    level: str
    service: str
    message: str

    @property
    def is_error(self) -> bool:
        return self.level in ERROR_LEVELS


def _parse_ts(value) -> datetime:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    text = str(value).strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def parse_line(line: str) -> Event | None:
    line = line.strip()
    if not line:
        return None
    if line.startswith("{"):
        try:
            data = json.loads(line)
            level = str(data.get("level") or "INFO").upper()
            return Event(
                timestamp=_parse_ts(data["ts"] if "ts" in data else data["timestamp"]),
                level="WARN" if level == "WARNING" else level,
                service=str(data.get("service") or "unknown"),
                message=str(data.get("msg") or data.get("message") or ""),
            )
        except (ValueError, KeyError, TypeError):
            return None
    match = _PLAIN_RE.match(line)
    if not match or match.group("level") not in LEVELS:
        return None
    level = match.group("level")
    try:
        timestamp = _parse_ts(match.group("ts"))
    except ValueError:
        return None
    return Event(
        timestamp=timestamp,
        level="WARN" if level == "WARNING" else level,
        service=match.group("service"),
        message=match.group("message"),
    )


@dataclass
class ParseStats:
    parsed: int = 0
    skipped: int = 0


def parse_stream(lines: Iterable[str], stats: ParseStats | None = None) -> Iterator[Event]:
    """Yield events one at a time; the input is never loaded whole."""
    for line in lines:
        event = parse_line(line)
        if event is None:
            if stats is not None and line.strip():
                stats.skipped += 1
            continue
        if stats is not None:
            stats.parsed += 1
        yield event
