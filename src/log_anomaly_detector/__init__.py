"""Streaming log parser with error-rate spike detection."""

from .config import AppConfig, load_config
from .detector import (
    DetectorConfig, Incident, Window, bucketize, detect, detect_events, z_scores,
)
from .errors import (
    ConfigError, LogAnomalyError, NotFoundError, StorageError, ValidationError,
)
from .parser import Event, ParseStats, parse_line, parse_stream
from .service import AnalysisResult, AnalysisService, detect_per_service
from .storage import IncidentRepository, severity_for
from .synth import SyntheticLog, generate

__all__ = [
    "AnalysisResult", "AnalysisService", "AppConfig", "ConfigError",
    "DetectorConfig", "Event", "Incident", "IncidentRepository",
    "LogAnomalyError", "NotFoundError", "ParseStats", "StorageError",
    "SyntheticLog", "ValidationError", "Window", "bucketize", "detect",
    "detect_events", "detect_per_service", "generate", "load_config",
    "parse_line", "parse_stream", "severity_for", "z_scores",
]
__version__ = "0.2.0"
