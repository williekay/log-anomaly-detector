"""Deterministic synthetic logs with a planted error spike.

The demo needs ground truth to measure detection against, so it generates
its own logs: a steady baseline error rate, then a spike window where one
service starts failing hard, then recovery. Seeded, so every run is the
same and the numbers in the README reproduce.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class SyntheticLog:
    lines: tuple[str, ...]
    spike_start: datetime
    spike_end: datetime
    spike_service: str


def generate(
    minutes: int = 60,
    events_per_minute: int = 120,
    baseline_error_rate: float = 0.01,
    spike_error_rate: float = 0.45,
    spike_start_minute: int = 40,
    spike_minutes: int = 6,
    seed: int = 7,
) -> SyntheticLog:
    rng = random.Random(seed)
    start = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    services = ["api", "web", "worker"]
    lines: list[str] = []
    for minute in range(minutes):
        in_spike = spike_start_minute <= minute < spike_start_minute + spike_minutes
        for n in range(events_per_minute):
            ts = start + timedelta(minutes=minute, seconds=(n * 60) // events_per_minute)
            service = rng.choice(services)
            rate = baseline_error_rate
            if in_spike and service == "api":
                rate = spike_error_rate
            if rng.random() < rate:
                level, message = "ERROR", f"request failed status=502 id={minute}-{n}"
            elif rng.random() < 0.02:
                level, message = "WARN", f"slow query ms={rng.randint(400, 900)}"
            else:
                level, message = "INFO", f"request ok status=200 ms={rng.randint(3, 80)}"
            lines.append(f"{ts.strftime('%Y-%m-%dT%H:%M:%SZ')} {level} {service} {message}")
    # A couple of malformed lines, because real logs always have them.
    lines.insert(100, "this is not a log line at all")
    lines.insert(2000, "{broken json")
    return SyntheticLog(
        lines=tuple(lines),
        spike_start=start + timedelta(minutes=spike_start_minute),
        spike_end=start + timedelta(minutes=spike_start_minute + spike_minutes),
        spike_service="api",
    )
