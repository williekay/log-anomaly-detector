"""Service, storage, config, API, and CLI tests (the layered additions)."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from log_anomaly_detector.api import handle_request
from log_anomaly_detector.cli import main
from log_anomaly_detector.config import AppConfig, load_config
from log_anomaly_detector.detector import DetectorConfig
from log_anomaly_detector.errors import ConfigError, NotFoundError, ValidationError
from log_anomaly_detector.logging_setup import JsonFormatter, configure_logging
from log_anomaly_detector.service import AnalysisService, summarize_services
from log_anomaly_detector.parser import parse_stream
from log_anomaly_detector.storage import IncidentRepository, severity_for
from log_anomaly_detector.synth import generate


def make_stack():
    repo = IncidentRepository(":memory:")
    return AnalysisService(AppConfig(), repo), repo


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        config = load_config(env={})
        self.assertEqual(config.port, 8080)
        self.assertEqual(config.detector.z_threshold, 3.0)

    def test_env_overrides(self):
        config = load_config(env={"LOG_ANOMALY_PORT": "9090",
                                  "LOG_ANOMALY_Z_THRESHOLD": "4.5"})
        self.assertEqual((config.port, config.detector.z_threshold), (9090, 4.5))

    def test_invalid_env_value_raises_config_error(self):
        with self.assertRaises(ConfigError):
            load_config(env={"LOG_ANOMALY_PORT": "not-a-port"})

    def test_invalid_combination_rejected(self):
        with self.assertRaises(ConfigError):
            load_config(env={"LOG_ANOMALY_MIN_BASELINE_WINDOWS": "99"})

    def test_config_file_and_env_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"port": 7000, "z_threshold": 2.5}))
            config = load_config(env={"LOG_ANOMALY_PORT": "7001"},
                                 config_file=path)
            self.assertEqual(config.port, 7001)          # env wins
            self.assertEqual(config.detector.z_threshold, 2.5)  # file fills in

    def test_missing_config_file_raises(self):
        with self.assertRaises(ConfigError):
            load_config(env={}, config_file="/nonexistent/config.json")


class ServiceTests(unittest.TestCase):
    def test_planted_spike_end_to_end_with_persistence(self):
        service, repo = make_stack()
        result = service.analyze_lines(generate().lines, source="synthetic-test")
        self.assertEqual(len(result.incidents), 1)
        self.assertEqual(result.incidents[0].top_error_service, "api")
        self.assertIsNotNone(result.run_id)
        self.assertEqual(repo.metrics()["incidents"], 1)

    def test_per_service_detection_finds_api(self):
        service, _ = make_stack()
        result = service.analyze_lines(generate().lines)
        self.assertIn("api", result.per_service_incidents)

    def test_service_summary_counts(self):
        events = list(parse_stream(generate().lines))
        summary = summarize_services(events)
        self.assertEqual(set(summary), {"api", "web", "worker"})
        self.assertGreater(summary["api"]["errors"], summary["web"]["errors"])

    def test_line_limit_enforced(self):
        service = AnalysisService(AppConfig(max_lines_per_request=3))
        with self.assertRaises(ValidationError):
            service.analyze_lines(["x"] * 4)

    def test_missing_file_raises_validation_error(self):
        service, _ = make_stack()
        with self.assertRaises(ValidationError):
            service.analyze_file("/nonexistent/app.log")

    def test_result_dict_is_json_serializable(self):
        service, _ = make_stack()
        payload = service.analyze_lines(generate().lines).to_dict()
        json.dumps(payload)  # must not raise
        self.assertEqual(payload["incidents"][0]["severity"], "critical")


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.service, self.repo = make_stack()
        self.service.analyze_lines(generate().lines, source="synthetic-test")

    def test_list_and_filter_incidents(self):
        page = self.repo.list_incidents(service="api")
        self.assertEqual(page["total"], 1)
        self.assertEqual(self.repo.list_incidents(service="nope")["total"], 0)

    def test_pagination_validation(self):
        with self.assertRaises(ValidationError):
            self.repo.list_incidents(page=0)
        with self.assertRaises(ValidationError):
            self.repo.list_incidents(page_size=500)

    def test_unknown_severity_rejected(self):
        with self.assertRaises(ValidationError):
            self.repo.list_incidents(severity="catastrophic")

    def test_get_incident_and_not_found(self):
        incident = self.repo.list_incidents()["items"][0]
        self.assertEqual(self.repo.get_incident(incident["id"])["id"], incident["id"])
        with self.assertRaises(NotFoundError):
            self.repo.get_incident(99999)

    def test_metrics_shape(self):
        metrics = self.repo.metrics()
        self.assertEqual(metrics["runs"], 1)
        self.assertEqual(metrics["incidents_by_service"], {"api": 1})

    def test_severity_labels(self):
        from datetime import datetime, timezone
        from log_anomaly_detector.detector import Incident
        base = dict(start=datetime.now(timezone.utc),
                    end=datetime.now(timezone.utc), windows=1,
                    total_errors=5, top_error_service="api")
        self.assertEqual(severity_for(Incident(
            peak_error_rate=0.5, peak_z_score=30, **base)), "critical")
        self.assertEqual(severity_for(Incident(
            peak_error_rate=0.06, peak_z_score=3.5, **base)), "minor")


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.service, self.repo = make_stack()

    def call(self, method, path, query=None, body=None):
        return handle_request(self.service, self.repo, method, path, query, body)

    def test_health_and_metrics(self):
        self.assertEqual(self.call("GET", "/health")[0], 200)
        status, payload = self.call("GET", "/metrics")
        self.assertEqual((status, payload["runs"]), (200, 0))

    def test_analyze_then_query_incidents(self):
        status, payload = self.call(
            "POST", "/analyze", body={"lines": list(generate().lines),
                                      "source": "synthetic-test"})
        self.assertEqual(status, 201)
        self.assertEqual(len(payload["incidents"]), 1)
        status, page = self.call("GET", "/incidents", {"service": ["api"]})
        self.assertEqual((status, page["total"]), (200, 1))
        incident_id = page["items"][0]["id"]
        status, one = self.call("GET", f"/incidents/{incident_id}")
        self.assertEqual(status, 200)
        self.assertEqual(one["top_error_service"], "api")

    def test_analyze_validation_errors(self):
        self.assertEqual(self.call("POST", "/analyze", body={})[0], 400)
        self.assertEqual(
            self.call("POST", "/analyze", body={"lines": [1, 2]})[0], 400)

    def test_unknown_route_and_wrong_method(self):
        self.assertEqual(self.call("GET", "/nope")[0], 404)
        self.assertEqual(self.call("DELETE", "/incidents")[0], 405)

    def test_bad_pagination_param(self):
        self.assertEqual(
            self.call("GET", "/incidents", {"page": ["abc"]})[0], 400)

    def test_missing_incident_404(self):
        self.assertEqual(self.call("GET", "/incidents/4242")[0], 404)


class CliTests(unittest.TestCase):
    def test_seed_then_incidents_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "runs.db")
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["seed", "--db", db]), 0)
            self.assertIn('"synthetic"', out.getvalue())
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(
                    main(["incidents", "--db", db, "--service", "api"]), 0)
            self.assertEqual(json.loads(out.getvalue())["total"], 1)

    def test_analyze_json_exit_code_on_incident(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.log"
            path.write_text("\n".join(generate().lines))
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["analyze", str(path), "--json"])
            self.assertEqual(code, 1)
            self.assertEqual(len(json.loads(out.getvalue())["incidents"]), 1)

    def test_legacy_file_argument_still_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.log"
            path.write_text("\n".join(generate().lines))
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main([str(path)]), 1)
            self.assertIn("1 incident(s)", out.getvalue())

    def test_missing_file_exit_2(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(main(["analyze", "/nonexistent.log"]), 2)


class LoggingTests(unittest.TestCase):
    def test_json_formatter_includes_extra_fields(self):
        import logging
        record = logging.LogRecord("x", logging.INFO, __file__, 1,
                                   "hello", (), None)
        record.run_id = 7
        payload = json.loads(JsonFormatter().format(record))
        self.assertEqual(payload["message"], "hello")
        self.assertEqual(payload["run_id"], 7)

    def test_configure_logging_idempotent(self):
        logger = configure_logging("DEBUG")
        handlers = len(logger.handlers)
        configure_logging("INFO")
        self.assertEqual(len(logger.handlers), handlers)


if __name__ == "__main__":
    unittest.main()
