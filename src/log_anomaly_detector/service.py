"""Service layer: one analysis entry point shared by CLI, API, and demo.

On top of the original aggregate detector this adds per-service detection
(the limitation I called out in the first README: a small service failing
at 100% can hide inside a healthy aggregate), a per-service error summary,
and optional persistence of every run.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .config import AppConfig
from .detector import DetectorConfig, Incident, Window, bucketize, detect
from .errors import ValidationError
from .parser import Event, ParseStats, parse_stream
from .storage import IncidentRepository, severity_for

logger = logging.getLogger("log_anomaly_detector.service")


@dataclass
class AnalysisResult:
    source: str
    events_parsed: int
    lines_skipped: int
    windows: list[Window]
    incidents: list[Incident]
    per_service_incidents: dict[str, list[Incident]] = field(default_factory=dict)
    service_summary: dict[str, dict] = field(default_factory=dict)
    run_id: int | None = None

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "source": self.source,
            "events_parsed": self.events_parsed,
            "lines_skipped": self.lines_skipped,
            "windows": len(self.windows),
            "incidents": [incident_dict(i) for i in self.incidents],
            "per_service_incidents": {
                svc: [incident_dict(i) for i in items]
                for svc, items in sorted(self.per_service_incidents.items())
            },
            "service_summary": self.service_summary,
        }


def incident_dict(incident: Incident) -> dict:
    return {
        "start": incident.start.isoformat(),
        "end": incident.end.isoformat(),
        "windows": incident.windows,
        "duration_seconds": incident.duration_seconds,
        "peak_error_rate": round(incident.peak_error_rate, 6),
        "peak_z_score": round(incident.peak_z_score, 3),
        "total_errors": incident.total_errors,
        "top_error_service": incident.top_error_service,
        "severity": severity_for(incident),
    }


def summarize_services(events: list[Event]) -> dict[str, dict]:
    totals: Counter = Counter()
    errors: Counter = Counter()
    levels: dict[str, Counter] = defaultdict(Counter)
    for event in events:
        totals[event.service] += 1
        levels[event.service][event.level] += 1
        if event.is_error:
            errors[event.service] += 1
    return {
        svc: {
            "events": totals[svc],
            "errors": errors[svc],
            "error_rate": round(errors[svc] / totals[svc], 6) if totals[svc] else 0.0,
            "levels": dict(sorted(levels[svc].items())),
        }
        for svc in sorted(totals)
    }


def detect_per_service(events: list[Event],
                       config: DetectorConfig) -> dict[str, list[Incident]]:
    """Run the same detector on each service's events in isolation."""
    by_service: dict[str, list[Event]] = defaultdict(list)
    for event in events:
        by_service[event.service].append(event)
    found: dict[str, list[Incident]] = {}
    for service, service_events in sorted(by_service.items()):
        windows = bucketize(service_events, config.window_seconds)
        incidents = detect(windows, config)
        if incidents:
            found[service] = incidents
    return found


class AnalysisService:
    def __init__(self, config: AppConfig | None = None,
                 repository: IncidentRepository | None = None):
        self.config = (config or AppConfig()).validate()
        self.repository = repository

    def analyze_lines(self, lines: Iterable[str], *, source: str = "inline",
                      persist: bool = True,
                      per_service: bool = True) -> AnalysisResult:
        materialized = list(lines)
        if len(materialized) > self.config.max_lines_per_request:
            raise ValidationError(
                f"too many lines: {len(materialized)} exceeds limit "
                f"{self.config.max_lines_per_request}")
        stats = ParseStats()
        events = list(parse_stream(materialized, stats))
        windows = bucketize(events, self.config.detector.window_seconds)
        incidents = detect(windows, self.config.detector)
        result = AnalysisResult(
            source=source,
            events_parsed=stats.parsed,
            lines_skipped=stats.skipped,
            windows=windows,
            incidents=incidents,
            per_service_incidents=(
                detect_per_service(events, self.config.detector) if per_service else {}),
            service_summary=summarize_services(events),
        )
        if persist and self.repository is not None:
            result.run_id = self.repository.save_run(
                source=source, events_parsed=stats.parsed,
                lines_skipped=stats.skipped, windows=len(windows),
                incidents=incidents)
        logger.info("analysis complete", extra={
            "source": source, "events": stats.parsed, "skipped": stats.skipped,
            "incidents": len(incidents), "run_id": result.run_id})
        return result

    def analyze_file(self, path: str | Path, **kwargs) -> AnalysisResult:
        path = Path(path)
        if not path.is_file():
            raise ValidationError(f"log file not found: {path}")
        with path.open(encoding="utf-8", errors="replace") as handle:
            return self.analyze_lines(handle, source=str(path), **kwargs)

    def analyze_text(self, text: str, **kwargs) -> AnalysisResult:
        if not isinstance(text, str):
            raise ValidationError("text must be a string")
        return self.analyze_lines(text.splitlines(), **kwargs)
