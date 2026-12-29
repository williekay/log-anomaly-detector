"""Configuration from environment variables and/or a JSON file.

Precedence, lowest to highest: defaults < JSON file < environment.
Every value is validated at load time so a typo fails fast at startup
instead of halfway through an analysis.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .detector import DetectorConfig
from .errors import ConfigError

_PREFIX = "LOG_ANOMALY_"


@dataclass(frozen=True)
class AppConfig:
    detector: DetectorConfig = field(default_factory=DetectorConfig)
    host: str = "127.0.0.1"
    port: int = 8080
    database_path: str = "log-anomaly.db"
    log_level: str = "INFO"
    max_lines_per_request: int = 200_000

    def validate(self) -> "AppConfig":
        d = self.detector
        problems = []
        if d.window_seconds <= 0:
            problems.append("window_seconds must be > 0")
        if d.baseline_windows < 1 or d.min_baseline_windows < 1:
            problems.append("baseline window counts must be >= 1")
        if d.min_baseline_windows > d.baseline_windows:
            problems.append("min_baseline_windows cannot exceed baseline_windows")
        if d.z_threshold <= 0:
            problems.append("z_threshold must be > 0")
        if d.min_errors < 1:
            problems.append("min_errors must be >= 1")
        if not 0 <= d.min_error_rate <= 1:
            problems.append("min_error_rate must be between 0 and 1")
        if not 1 <= self.port <= 65535:
            problems.append("port must be between 1 and 65535")
        if self.max_lines_per_request < 1:
            problems.append("max_lines_per_request must be >= 1")
        if self.log_level.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            problems.append(f"unknown log_level: {self.log_level}")
        if problems:
            raise ConfigError("; ".join(problems))
        return self


def _coerce(name: str, raw, kind):
    try:
        return kind(raw)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"invalid value for {name}: {raw!r}") from exc


def load_config(env: dict | None = None, config_file: str | Path | None = None) -> AppConfig:
    env = os.environ if env is None else env
    file_values: dict = {}
    path = config_file or env.get(_PREFIX + "CONFIG_FILE")
    if path:
        try:
            file_values = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConfigError(f"cannot read config file {path}: {exc}") from exc
        if not isinstance(file_values, dict):
            raise ConfigError("config file must contain a JSON object")

    def pick(name: str, default, kind):
        env_key = _PREFIX + name.upper()
        if env_key in env:
            return _coerce(env_key, env[env_key], kind)
        if name in file_values:
            return _coerce(name, file_values[name], kind)
        return default

    detector = DetectorConfig(
        window_seconds=pick("window_seconds", 60, int),
        baseline_windows=pick("baseline_windows", 10, int),
        min_baseline_windows=pick("min_baseline_windows", 5, int),
        z_threshold=pick("z_threshold", 3.0, float),
        min_errors=pick("min_errors", 5, int),
        min_error_rate=pick("min_error_rate", 0.05, float),
    )
    return AppConfig(
        detector=detector,
        host=pick("host", "127.0.0.1", str),
        port=pick("port", 8080, int),
        database_path=pick("database_path", "log-anomaly.db", str),
        log_level=pick("log_level", "INFO", str),
        max_lines_per_request=pick("max_lines_per_request", 200_000, int),
    ).validate()
