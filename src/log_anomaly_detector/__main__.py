"""CLI: python -m log_anomaly_detector [logfile]  (stdin when omitted)"""

import sys
from pathlib import Path

from .detector import DetectorConfig, detect_events
from .parser import ParseStats, parse_stream


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    lines = Path(args[0]).read_text(encoding="utf-8").splitlines() if args else sys.stdin
    stats = ParseStats()
    windows, incidents = detect_events(parse_stream(lines, stats), DetectorConfig())
    print(f"{stats.parsed} events parsed, {stats.skipped} skipped, "
          f"{len(windows)} windows, {len(incidents)} incident(s)")
    for incident in incidents:
        print(f"  {incident.start.isoformat()} to {incident.end.isoformat()}: "
              f"peak error rate {incident.peak_error_rate:.1%}, "
              f"z={incident.peak_z_score:.1f}, {incident.total_errors} errors, "
              f"top service {incident.top_error_service}")
    return 1 if incidents else 0


if __name__ == "__main__":
    raise SystemExit(main())
