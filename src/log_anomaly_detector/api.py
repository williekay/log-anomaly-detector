"""HTTP-shaped API layer, testable without a socket.

handle_request(service, repository, method, path, query, body)
    -> (status, payload dict)

server.py is a thin http.server wrapper around this, so every route is
unit-tested offline and the socket code stays boring.
"""

from __future__ import annotations

from .errors import NotFoundError, ValidationError
from .service import AnalysisService
from .storage import IncidentRepository


def _int_param(query: dict, name: str, default: int) -> int:
    raw = query.get(name, [None])[0]
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValidationError(f"{name} must be an integer") from exc


def handle_request(service: AnalysisService, repository: IncidentRepository,
                   method: str, path: str, query: dict | None = None,
                   body: dict | None = None) -> tuple[int, dict]:
    query = query or {}
    body = body or {}
    parts = [p for p in path.split("/") if p]
    try:
        if method == "GET" and parts == ["health"]:
            return 200, {"status": "ok", "service": "log-anomaly-detector"}
        if method == "GET" and parts == ["metrics"]:
            return 200, repository.metrics()
        if method == "POST" and parts == ["analyze"]:
            lines = body.get("lines")
            text = body.get("text")
            if lines is not None:
                if not isinstance(lines, list) or not all(
                        isinstance(x, str) for x in lines):
                    raise ValidationError("lines must be a list of strings")
                result = service.analyze_lines(
                    lines, source=str(body.get("source", "api")))
            elif isinstance(text, str):
                result = service.analyze_text(
                    text, source=str(body.get("source", "api")))
            else:
                raise ValidationError("provide 'lines' (list) or 'text' (string)")
            return 201, result.to_dict()
        if method == "GET" and parts == ["incidents"]:
            return 200, repository.list_incidents(
                page=_int_param(query, "page", 1),
                page_size=_int_param(query, "page_size", 20),
                service=query.get("service", [None])[0],
                severity=query.get("severity", [None])[0])
        if method == "GET" and len(parts) == 2 and parts[0] == "incidents":
            try:
                incident_id = int(parts[1])
            except ValueError as exc:
                raise ValidationError("incident id must be an integer") from exc
            return 200, repository.get_incident(incident_id)
        if method == "GET" and parts == ["runs"]:
            return 200, repository.list_runs(
                page=_int_param(query, "page", 1),
                page_size=_int_param(query, "page_size", 20))
        if parts and parts[0] in {"health", "metrics", "analyze", "incidents", "runs"}:
            return 405, {"error": f"method {method} not allowed for {path}"}
        return 404, {"error": f"no route for {method} {path}"}
    except NotFoundError as exc:
        return 404, {"error": str(exc)}
    except ValidationError as exc:
        return 400, {"error": str(exc)}
