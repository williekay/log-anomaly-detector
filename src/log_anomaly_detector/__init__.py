"""Streaming log parser with error-rate spike detection."""

from .detector import (
    DetectorConfig, Incident, Window, bucketize, detect, detect_events, z_scores,
)
from .parser import Event, ParseStats, parse_line, parse_stream
from .synth import SyntheticLog, generate

__all__ = [
    "DetectorConfig", "Event", "Incident", "ParseStats", "SyntheticLog",
    "Window", "bucketize", "detect", "detect_events", "generate",
    "parse_line", "parse_stream", "z_scores",
]
__version__ = "0.1.0"
