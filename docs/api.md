# API

Base: `python -m log_anomaly_detector serve --port 8080`. JSON in and out.
Errors are `{"error": "..."}` with 400 (validation), 404 (unknown route or
incident), 405 (wrong method), 413 (body over 10 MiB).

| Route | Description |
|---|---|
| `GET /health` | Liveness: `{"status": "ok", ...}` |
| `GET /metrics` | Run/incident totals, incidents by severity and service |
| `POST /analyze` | Body `{"lines": [...]}` or `{"text": "..."}`, optional `source`. 201 with incidents, per-service incidents, service summary |
| `GET /incidents` | Paginated (`page`, `page_size` 1-200), filters `service`, `severity` |
| `GET /incidents/{id}` | One stored incident |
| `GET /runs` | Paginated analysis runs, newest first |

CLI equivalents: `analyze`, `incidents`, `runs`, `seed` (synthetic demo
data, labelled), `serve`, `demo`, plus the legacy `python -m
log_anomaly_detector [file]` form. Exit codes: 0 clean, 1 incidents found,
2 usage/config/input error.
