"""Offline demo: generate logs with a planted spike, then detect it.

Ground truth is known because I planted it: minutes 40-46, service ``api``,
error rate jumps from about 1% to about 45% on that service. The measured
question is whether the detector finds exactly that, with no false alarms
in the other 54 minutes.
"""

from __future__ import annotations

import time

from .detector import DetectorConfig, detect_events
from .parser import ParseStats, parse_stream
from .synth import generate


def run_demo() -> None:
    log = generate()
    stats = ParseStats()
    started = time.perf_counter()
    windows, incidents = detect_events(
        parse_stream(log.lines, stats), DetectorConfig()
    )
    elapsed_ms = (time.perf_counter() - started) * 1000

    print(f"Generated {len(log.lines)} log lines over 60 minutes "
          f"(planted spike {log.spike_start:%H:%M}-{log.spike_end:%H:%M} UTC, "
          f"service {log.spike_service})")
    print(f"Parsed {stats.parsed} events, skipped {stats.skipped} malformed lines")
    print(f"Bucketed into {len(windows)} one-minute windows")
    baseline = [w.error_rate for w in windows[:35]]
    print(f"Baseline error rate (first 35 min): {sum(baseline)/len(baseline):.2%}")
    print(f"Incidents detected: {len(incidents)}")
    for incident in incidents:
        delay = (incident.start - log.spike_start).total_seconds()
        print(
            f"  {incident.start:%H:%M}-{incident.end:%H:%M} UTC, "
            f"{incident.windows} windows, peak error rate "
            f"{incident.peak_error_rate:.1%}, peak z-score "
            f"{incident.peak_z_score:.1f}, {incident.total_errors} errors, "
            f"top service {incident.top_error_service}, "
            f"detection delay {delay:.0f}s after spike start"
        )
    rate = stats.parsed / (elapsed_ms / 1000) if elapsed_ms else 0
    print(f"Throughput: {stats.parsed} events in {elapsed_ms:.1f} ms "
          f"({rate:,.0f} events/sec)")

    assert len(incidents) == 1, f"expected exactly 1 incident, got {len(incidents)}"
    assert incidents[0].top_error_service == log.spike_service
    print("Result: planted spike detected as one incident, no false alarms.")


if __name__ == "__main__":
    run_demo()
