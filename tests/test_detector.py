import unittest
from datetime import datetime, timedelta, timezone

from log_anomaly_detector.detector import (
    DetectorConfig, Window, bucketize, detect, detect_events, z_scores,
)
from log_anomaly_detector.parser import Event, ParseStats, parse_line, parse_stream
from log_anomaly_detector.synth import generate

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def window(minute, total, errors, service="api"):
    w = Window(start=T0 + timedelta(minutes=minute), total=total, errors=errors)
    if errors:
        w.services[service] = errors
    return w


class ParserTests(unittest.TestCase):
    def test_parses_plain_line(self):
        event = parse_line("2026-12-01T10:00:00Z ERROR api request failed")
        self.assertEqual((event.level, event.service), ("ERROR", "api"))
        self.assertTrue(event.is_error)

    def test_parses_json_line(self):
        event = parse_line('{"ts": "2026-12-01T10:00:00Z", "level": "warning",'
                           ' "service": "web", "msg": "slow"}')
        self.assertEqual(event.level, "WARN")
        self.assertFalse(event.is_error)

    def test_parses_epoch_timestamp(self):
        event = parse_line('{"ts": 1764583200, "level": "INFO", "service": "api"}')
        self.assertIsNotNone(event.timestamp.tzinfo)

    def test_garbage_returns_none(self):
        self.assertIsNone(parse_line("not a log line"))
        self.assertIsNone(parse_line("{broken json"))
        self.assertIsNone(parse_line(""))

    def test_unknown_level_rejected(self):
        self.assertIsNone(parse_line("2026-12-01T10:00:00Z BANANA api hello"))

    def test_stream_counts_skipped(self):
        stats = ParseStats()
        events = list(parse_stream(
            ["2026-12-01T10:00:00Z INFO api ok", "junk", ""], stats))
        self.assertEqual(len(events), 1)
        self.assertEqual((stats.parsed, stats.skipped), (1, 1))


class DetectorTests(unittest.TestCase):
    def test_bucketize_fills_gaps(self):
        events = [
            Event(T0, "INFO", "api", "ok"),
            Event(T0 + timedelta(minutes=3), "ERROR", "api", "bad"),
        ]
        windows = bucketize(events, 60)
        self.assertEqual(len(windows), 4)
        self.assertEqual(windows[1].total, 0)
        self.assertEqual(windows[3].errors, 1)

    def test_spike_detected_as_one_incident(self):
        windows = [window(m, 100, 1) for m in range(20)]
        windows += [window(m, 100, 40) for m in range(20, 24)]
        windows += [window(m, 100, 1) for m in range(24, 30)]
        incidents = detect(windows, DetectorConfig())
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0].windows, 4)
        self.assertEqual(incidents[0].top_error_service, "api")
        self.assertAlmostEqual(incidents[0].peak_error_rate, 0.4)

    def test_flat_baseline_no_false_alarm(self):
        windows = [window(m, 100, 2) for m in range(30)]
        self.assertEqual(detect(windows, DetectorConfig()), [])

    def test_tiny_window_high_rate_ignored(self):
        # 1 error in 2 events is 50%, but below min_errors it must not alert.
        windows = [window(m, 100, 1) for m in range(15)] + [window(15, 2, 1)]
        self.assertEqual(detect(windows, DetectorConfig()), [])

    def test_no_baseline_no_detection(self):
        windows = [window(m, 100, 50) for m in range(3)]
        self.assertEqual(detect(windows, DetectorConfig()), [])
        self.assertEqual(z_scores(windows, DetectorConfig()), [None, None, None])

    def test_two_separate_spikes_two_incidents(self):
        windows = [window(m, 100, 1) for m in range(15)]
        windows += [window(15, 100, 40), window(16, 100, 40)]
        windows += [window(m, 100, 1) for m in range(17, 27)]
        windows += [window(27, 100, 40)]
        self.assertEqual(len(detect(windows, DetectorConfig())), 2)

    def test_planted_spike_end_to_end(self):
        log = generate()
        stats = ParseStats()
        windows, incidents = detect_events(parse_stream(log.lines, stats))
        self.assertEqual(stats.skipped, 2)
        self.assertEqual(len(windows), 60)
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0].start, log.spike_start)
        self.assertEqual(incidents[0].top_error_service, "api")
        self.assertGreater(incidents[0].peak_z_score, 3.0)


if __name__ == "__main__":
    unittest.main()
