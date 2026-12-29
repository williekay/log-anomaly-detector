"""Typed errors so callers can distinguish bad input from storage failures."""


class LogAnomalyError(Exception):
    """Base class for every error this package raises on purpose."""


class ConfigError(LogAnomalyError):
    """Invalid configuration value (env var, config file, or CLI flag)."""


class ValidationError(LogAnomalyError):
    """A request or argument failed validation."""


class NotFoundError(LogAnomalyError):
    """The requested run or incident does not exist."""


class StorageError(LogAnomalyError):
    """The SQLite repository could not complete an operation."""
