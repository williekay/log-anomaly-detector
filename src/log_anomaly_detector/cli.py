"""CLI with subcommands, plus the original one-shot behaviour.

    python -m log_anomaly_detector app.log          # legacy: analyze a file
    cat app.log | python -m log_anomaly_detector    # legacy: analyze stdin
    python -m log_anomaly_detector analyze app.log --json --db runs.db
    python -m log_anomaly_detector incidents --db runs.db --service api
    python -m log_anomaly_detector seed --db runs.db   # synthetic demo data
    python -m log_anomaly_detector serve --port 8080
    python -m log_anomaly_detector demo

Exit code 1 when an analysis finds incidents, so cron/CI can gate on it.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace

from .config import load_config
from .errors import LogAnomalyError
from .logging_setup import configure_logging
from .service import AnalysisService
from .storage import IncidentRepository

_SUBCOMMANDS = {"analyze", "incidents", "runs", "seed", "serve", "demo"}


def _print_result(result) -> None:
    print(f"{result.events_parsed} events parsed, {result.lines_skipped} skipped, "
          f"{len(result.windows)} windows, {len(result.incidents)} incident(s)")
    for incident in result.incidents:
        print(f"  {incident.start.isoformat()} to {incident.end.isoformat()}: "
              f"peak error rate {incident.peak_error_rate:.1%}, "
              f"z={incident.peak_z_score:.1f}, {incident.total_errors} errors, "
              f"top service {incident.top_error_service}")
    for service, items in result.per_service_incidents.items():
        print(f"  per-service: {service} has {len(items)} incident(s)")


def _legacy(argv: list[str]) -> int:
    config = load_config()
    service = AnalysisService(config)
    if argv:
        result = service.analyze_file(argv[0], persist=False)
    else:
        result = service.analyze_lines(sys.stdin, source="stdin", persist=False)
    _print_result(result)
    return 1 if result.incidents else 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in _SUBCOMMANDS:
        try:
            return _legacy(args)
        except LogAnomalyError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    parser = argparse.ArgumentParser(prog="log-anomaly-detector")
    sub = parser.add_subparsers(dest="command", required=True)

    p_analyze = sub.add_parser("analyze", help="analyze a log file (or stdin with -)")
    p_analyze.add_argument("path")
    p_analyze.add_argument("--db", help="SQLite path; persist the run there")
    p_analyze.add_argument("--json", action="store_true")
    p_analyze.add_argument("--z-threshold", type=float)
    p_analyze.add_argument("--window-seconds", type=int)

    for name in ("incidents", "runs"):
        p = sub.add_parser(name, help=f"list stored {name}")
        p.add_argument("--db", default="log-anomaly.db")
        p.add_argument("--page", type=int, default=1)
        p.add_argument("--page-size", type=int, default=20)
        if name == "incidents":
            p.add_argument("--service")
            p.add_argument("--severity", choices=["minor", "major", "critical"])

    p_seed = sub.add_parser("seed", help="store one synthetic demo run (labelled synthetic)")
    p_seed.add_argument("--db", default="log-anomaly.db")

    p_serve = sub.add_parser("serve", help="run the HTTP API")
    p_serve.add_argument("--host")
    p_serve.add_argument("--port", type=int)
    p_serve.add_argument("--db")

    sub.add_parser("demo", help="run the planted-spike demo")
    parsed = parser.parse_args(args)

    try:
        config = load_config()
        configure_logging(config.log_level)
        if parsed.command == "demo":
            from .demo import run_demo
            run_demo()
            return 0
        if parsed.command == "serve":
            from .server import serve
            overrides = {}
            if parsed.host:
                overrides["host"] = parsed.host
            if parsed.port:
                overrides["port"] = parsed.port
            if parsed.db:
                overrides["database_path"] = parsed.db
            serve(replace(config, **overrides).validate())
            return 0
        if parsed.command == "seed":
            from .synth import generate
            repository = IncidentRepository(parsed.db)
            service = AnalysisService(config, repository)
            result = service.analyze_lines(
                generate().lines, source="synthetic-seed")
            print(json.dumps({"seeded": "synthetic", "run_id": result.run_id,
                              "incidents": len(result.incidents)}, indent=2))
            return 0
        if parsed.command in ("incidents", "runs"):
            repository = IncidentRepository(parsed.db)
            if parsed.command == "incidents":
                payload = repository.list_incidents(
                    page=parsed.page, page_size=parsed.page_size,
                    service=parsed.service, severity=parsed.severity)
            else:
                payload = repository.list_runs(
                    page=parsed.page, page_size=parsed.page_size)
            print(json.dumps(payload, indent=2))
            return 0
        # analyze
        detector = config.detector
        if parsed.z_threshold is not None:
            detector = replace(detector, z_threshold=parsed.z_threshold)
        if parsed.window_seconds is not None:
            detector = replace(detector, window_seconds=parsed.window_seconds)
        config = replace(config, detector=detector).validate()
        repository = IncidentRepository(parsed.db) if parsed.db else None
        service = AnalysisService(config, repository)
        if parsed.path == "-":
            result = service.analyze_lines(sys.stdin, source="stdin")
        else:
            result = service.analyze_file(parsed.path)
        if parsed.json:
            print(json.dumps(result.to_dict(), indent=2))
        else:
            _print_result(result)
        return 1 if result.incidents else 0
    except LogAnomalyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
