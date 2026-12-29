"""SQLite repository for analysis runs and the incidents they found.

The detector itself is stateless; persistence exists so the API can answer
"what fired last night, for which service?" without re-reading log files.
One connection per operation keeps this safe under http.server's threading
without a connection pool I do not need at this scale.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .detector import Incident
from .errors import NotFoundError, StorageError, ValidationError

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    events_parsed INTEGER NOT NULL,
    lines_skipped INTEGER NOT NULL,
    windows INTEGER NOT NULL,
    incident_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    windows INTEGER NOT NULL,
    peak_error_rate REAL NOT NULL,
    peak_z_score REAL NOT NULL,
    total_errors INTEGER NOT NULL,
    top_error_service TEXT,
    severity TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_incidents_service ON incidents(top_error_service);
CREATE INDEX IF NOT EXISTS idx_incidents_start ON incidents(start);
"""


def severity_for(incident: Incident) -> str:
    """Coarse triage label. Deliberately simple and explainable."""
    if incident.peak_error_rate >= 0.25 or incident.peak_z_score >= 20:
        return "critical"
    if incident.peak_error_rate >= 0.10 or incident.peak_z_score >= 8:
        return "major"
    return "minor"


class IncidentRepository:
    def __init__(self, database_path: str | Path = ":memory:"):
        self.database_path = str(database_path)
        self._lock = threading.Lock()
        # An in-memory database lives inside one connection, so keep that
        # connection open; file databases get a fresh connection per op.
        self._memory_conn = None
        if self.database_path == ":memory:":
            self._memory_conn = sqlite3.connect(
                ":memory:", check_same_thread=False)
            self._memory_conn.row_factory = sqlite3.Row
        try:
            with self._connect() as conn:
                conn.executescript(_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(f"cannot open database {database_path}: {exc}") from exc

    @contextmanager
    def _connect(self):
        if self._memory_conn is not None:
            with self._lock:
                try:
                    yield self._memory_conn
                    self._memory_conn.commit()
                except sqlite3.Error as exc:
                    self._memory_conn.rollback()
                    raise StorageError(str(exc)) from exc
            return
        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except sqlite3.Error as exc:
            conn.rollback()
            raise StorageError(str(exc)) from exc
        finally:
            conn.close()

    def save_run(self, *, source: str, events_parsed: int, lines_skipped: int,
                 windows: int, incidents: list[Incident]) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO runs (created_at, source, events_parsed,"
                " lines_skipped, windows, incident_count) VALUES (?,?,?,?,?,?)",
                (datetime.now(timezone.utc).isoformat(), source, events_parsed,
                 lines_skipped, windows, len(incidents)),
            )
            run_id = cursor.lastrowid
            conn.executemany(
                "INSERT INTO incidents (run_id, start, end, windows,"
                " peak_error_rate, peak_z_score, total_errors,"
                " top_error_service, severity) VALUES (?,?,?,?,?,?,?,?,?)",
                [(run_id, i.start.isoformat(), i.end.isoformat(), i.windows,
                  i.peak_error_rate, i.peak_z_score, i.total_errors,
                  i.top_error_service, severity_for(i)) for i in incidents],
            )
        return int(run_id)

    @staticmethod
    def _page(page: int, page_size: int) -> tuple[int, int]:
        if page < 1:
            raise ValidationError("page must be >= 1")
        if not 1 <= page_size <= 200:
            raise ValidationError("page_size must be between 1 and 200")
        return page_size, (page - 1) * page_size

    def list_incidents(self, *, page: int = 1, page_size: int = 20,
                       service: str | None = None,
                       severity: str | None = None) -> dict:
        limit, offset = self._page(page, page_size)
        clauses, params = [], []
        if service:
            clauses.append("top_error_service = ?")
            params.append(service)
        if severity:
            if severity not in {"minor", "major", "critical"}:
                raise ValidationError(f"unknown severity: {severity}")
            clauses.append("severity = ?")
            params.append(severity)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM incidents {where}", params).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM incidents {where} ORDER BY start DESC, id DESC"
                " LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()
        return {"items": [dict(r) for r in rows], "total": total,
                "page": page, "page_size": page_size}

    def get_incident(self, incident_id: int) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM incidents WHERE id = ?",
                               (incident_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"incident {incident_id} not found")
        return dict(row)

    def list_runs(self, *, page: int = 1, page_size: int = 20) -> dict:
        limit, offset = self._page(page, page_size)
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset)).fetchall()
        return {"items": [dict(r) for r in rows], "total": total,
                "page": page, "page_size": page_size}

    def metrics(self) -> dict:
        with self._connect() as conn:
            runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
            incidents = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
            by_severity = dict(conn.execute(
                "SELECT severity, COUNT(*) FROM incidents GROUP BY severity"))
            by_service = dict(conn.execute(
                "SELECT COALESCE(top_error_service, 'unknown'), COUNT(*)"
                " FROM incidents GROUP BY top_error_service"))
            events = conn.execute(
                "SELECT COALESCE(SUM(events_parsed), 0) FROM runs").fetchone()[0]
        return {"runs": runs, "incidents": incidents, "events_parsed": events,
                "incidents_by_severity": by_severity,
                "incidents_by_service": by_service}
