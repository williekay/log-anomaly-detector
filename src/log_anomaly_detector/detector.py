"""Error-rate spike detection with a rolling z-score baseline.

Events are bucketed into fixed windows (default 60s). For each window I
compute the error rate, then compare it with the mean and standard deviation
of the previous N windows. A window is anomalous when its z-score crosses a
threshold *and* it contains enough errors to matter, because 1 error in a
window of 2 events is a 50% error rate and also meaningless.

Consecutive anomalous windows merge into one incident, so a 10-minute outage
is one alert with a duration, not ten alerts.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .parser import Event


@dataclass
class Window:
    start: datetime
    total: int = 0
    errors: int = 0
    services: dict[str, int] = field(default_factory=dict)  # error count by service

    @property
    def error_rate(self) -> float:
        return self.errors / self.total if self.total else 0.0

    @property
    def top_error_service(self) -> str | None:
        if not self.services:
            return None
        return max(self.services, key=self.services.get)


@dataclass(frozen=True)
class Incident:
    start: datetime
    end: datetime
    windows: int
    peak_error_rate: float
    peak_z_score: float
    total_errors: int
    top_error_service: str | None

    @property
    def duration_seconds(self) -> float:
        return (self.end - self.start).total_seconds()


@dataclass(frozen=True)
class DetectorConfig:
    window_seconds: int = 60
    baseline_windows: int = 10
    min_baseline_windows: int = 5
    z_threshold: float = 3.0
    min_errors: int = 5
    min_error_rate: float = 0.05


def bucketize(events, window_seconds: int = 60) -> list[Window]:
    """Group events into time-ordered windows, filling gaps with empties."""
    windows: dict[int, Window] = {}
    for event in events:
        epoch = int(event.timestamp.timestamp())
        bucket = epoch - (epoch % window_seconds)
        window = windows.get(bucket)
        if window is None:
            window = Window(start=datetime.fromtimestamp(bucket, tz=event.timestamp.tzinfo))
            windows[bucket] = window
        window.total += 1
        if event.is_error:
            window.errors += 1
            window.services[event.service] = window.services.get(event.service, 0) + 1
    if not windows:
        return []
    ordered = [windows[key] for key in sorted(windows)]
    # Fill silent gaps so "no logs at all" is visible as empty windows and
    # the baseline is not computed across a hole in time.
    filled: list[Window] = []
    current = ordered[0].start
    by_start = {w.start: w for w in ordered}
    step = timedelta(seconds=window_seconds)
    while current <= ordered[-1].start:
        filled.append(by_start.get(current, Window(start=current)))
        current += step
    return filled


def _score(rate: float, baseline: list[float]) -> float:
    mean = statistics.fmean(baseline)
    stdev = statistics.pstdev(baseline)
    if stdev == 0:
        # Flat baseline: any real jump is infinitely unusual; report a
        # large finite score scaled by the jump so sorting still works.
        return 0.0 if rate <= mean else 10.0 + (rate - mean) * 100
    return (rate - mean) / stdev


def _is_flagged(window: Window, score: float | None, config: DetectorConfig) -> bool:
    return (
        score is not None
        and score >= config.z_threshold
        and window.errors >= config.min_errors
        and window.error_rate >= config.min_error_rate
    )


def z_scores(windows: list[Window], config: DetectorConfig) -> list[float | None]:
    """Z-score of each window vs the trailing baseline of *normal* windows.

    Flagged windows are kept out of the baseline. Without that, a sustained
    outage raises its own baseline within a few windows and the detector
    goes quiet while the incident is still happening, which is exactly the
    failure this design avoids.
    """
    scores: list[float | None] = []
    baseline: list[float] = []
    for window in windows:
        recent = baseline[-config.baseline_windows :]
        if len(recent) < config.min_baseline_windows:
            scores.append(None)
        else:
            scores.append(_score(window.error_rate, recent))
        if window.total > 0 and not _is_flagged(window, scores[-1], config):
            baseline.append(window.error_rate)
    return scores


def detect(windows: list[Window], config: DetectorConfig | None = None) -> list[Incident]:
    config = config or DetectorConfig()
    scores = z_scores(windows, config)
    flagged = [_is_flagged(w, s, config) for w, s in zip(windows, scores)]

    incidents: list[Incident] = []
    i = 0
    while i < len(windows):
        if not flagged[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(windows) and flagged[j + 1]:
            j += 1
        group = windows[i : j + 1]
        services: dict[str, int] = {}
        for window in group:
            for service, count in window.services.items():
                services[service] = services.get(service, 0) + count
        incidents.append(
            Incident(
                start=group[0].start,
                end=group[-1].start + timedelta(seconds=config.window_seconds),
                windows=len(group),
                peak_error_rate=max(w.error_rate for w in group),
                peak_z_score=max(s for s in scores[i : j + 1] if s is not None),
                total_errors=sum(w.errors for w in group),
                top_error_service=max(services, key=services.get) if services else None,
            )
        )
        i = j + 1
    return incidents


def detect_events(events, config: DetectorConfig | None = None) -> tuple[list[Window], list[Incident]]:
    config = config or DetectorConfig()
    windows = bucketize(events, config.window_seconds)
    return windows, detect(windows, config)
