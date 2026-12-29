# Log Anomaly Detector

I wanted the smallest honest version of "tell me when errors spike": parse
logs as a stream, bucket them into one-minute windows, and flag windows
whose error rate is a statistical outlier against a rolling baseline. No
ML, no training data, nothing I cannot explain in one paragraph to whoever
gets paged.

It started as a detector library. It is now a small layered service around
that detector: the same core, plus per-service detection, SQLite storage of
every run and incident, an HTTP API, a subcommand CLI, env/file config, and
structured JSON logging. Python 3.11+, standard library only.

## Architecture

```mermaid
flowchart TD
    CLI["cli.py<br/>analyze / incidents / runs / seed / serve / demo"] --> SVC
    API["api.py + server.py<br/>http.server, /analyze /incidents /health /metrics"] --> SVC
    SVC["service.py<br/>AnalysisService: aggregate + per-service detection"] --> CORE
    CORE["parser.py + detector.py<br/>streaming parse, windows, z-score baseline"] --> SVC
    SVC --> REPO["storage.py<br/>IncidentRepository (SQLite)"]
    CFG["config.py<br/>env / JSON file, validated"] --> SVC
    CFG --> API
```

Layer rules I kept: the parser and detector know nothing about HTTP, SQL,
or config files. The service layer is the only place that composes them.
The API layer is HTTP-shaped but socket-free (`handle_request(...)` returns
`(status, dict)`), so every route is unit-tested offline and `server.py`
stays a thin wrapper.

Details that matter in the detector:

- **Flagged windows stay out of the baseline.** My first version included
  them, and a sustained spike raised its own baseline until the detector
  went quiet mid-incident (it caught 2 of 6 spike windows). The test suite
  caught that; the baseline now only learns from normal windows.
- **Volume guards.** A window needs at least 5 errors and a 5% error rate
  to flag, so 1 error in a 2-event window (50%!) does not page anyone.
- **Cold start is silent.** Fewer than 5 baseline windows means no score
  and no alert, rather than alerting on noise.
- **Malformed lines are counted, not fatal.** Real logs have them; the
  parser skips and reports how many.
- **Per-service detection** runs the same detector on each service alone,
  because a small service failing at 100% can hide inside a healthy
  aggregate. Incidents get a coarse severity (`minor` / `major` /
  `critical`) from peak error rate and z-score.

## Quickstart

```bash
python scripts/demo.py                                   # planted-spike demo
PYTHONPATH=src python -m log_anomaly_detector app.log    # exit 1 if incident
cat app.log | PYTHONPATH=src python -m log_anomaly_detector
PYTHONPATH=src python -m log_anomaly_detector analyze app.log --json --db runs.db
PYTHONPATH=src python -m log_anomaly_detector incidents --db runs.db --service api
PYTHONPATH=src python -m log_anomaly_detector seed --db runs.db   # synthetic demo data
PYTHONPATH=src python -m log_anomaly_detector serve --port 8080
PYTHONPATH=src python -m unittest discover -s tests -v   # or: make test
docker compose up --build                                # API on :8080
```

Docker build and run verified Dec 29, 2026: image `williekay/log-anomaly-detector:local` built from this Dockerfile and the container health endpoint returned 200.

Configuration is env vars (`LOG_ANOMALY_*`, see `.env.example`) or a JSON
file (`LOG_ANOMALY_CONFIG_FILE`), validated at startup: a bad port or an
impossible baseline combination fails fast with a typed `ConfigError`
instead of halfway through an analysis.

## API examples (real output)

Seeding stores one synthetic run so the query endpoints have something to
show. The seed data is labelled synthetic in the source field and here:

```bash
$ python -m log_anomaly_detector seed --db runs.db
{
  "seeded": "synthetic",
  "run_id": 1,
  "incidents": 1
}

$ curl localhost:8080/health
{"status": "ok", "service": "log-anomaly-detector"}

$ curl localhost:8080/metrics
{"runs": 1, "incidents": 1, "events_parsed": 7200,
 "incidents_by_severity": {"critical": 1},
 "incidents_by_service": {"api": 1}}

$ curl "localhost:8080/incidents?service=api&page=1&page_size=20"
{"items": [{"id": 1, "run_id": 1, "start": "2026-12-01T10:40:00+00:00",
  "end": "2026-12-01T10:46:00+00:00", "windows": 6, "peak_error_rate": 0.2,
  "peak_z_score": 26.61, "total_errors": 118, "top_error_service": "api",
  "severity": "critical"}], "total": 1, "page": 1, "page_size": 20}
```

`POST /analyze` accepts `{"lines": [...]}` or `{"text": "..."}` and returns
the full result: aggregate incidents, per-service incidents, and a
per-service summary (events, errors, error rate, level counts). Full route
list in [docs/api.md](docs/api.md); design notes in
[docs/architecture.md](docs/architecture.md).

## Demo, measured

The demo generates its own logs so ground truth is known: 60 minutes at 120
events/minute across three services, about 1% baseline errors, then a
planted spike at minutes 40-46 where `api` jumps to about 45% errors, plus
2 malformed lines. Seeded, so it reproduces exactly. Real output from my
latest run:

```
Generated 7202 log lines over 60 minutes (planted spike 10:40-10:46 UTC, service api)
Parsed 7200 events, skipped 2 malformed lines
Bucketed into 60 one-minute windows
Baseline error rate (first 35 min): 0.81%
Incidents detected: 1
  10:40-10:46 UTC, 6 windows, peak error rate 20.0%, peak z-score 26.6, 118 errors, top service api, detection delay 0s after spike start
Throughput: 7200 events in 36.5 ms (197,524 events/sec)
Result: planted spike detected as one incident, no false alarms.
```

All 6 spike windows detected as one incident, zero false alarms in the
other 54 minutes. Peak window error rate is 20% (not 45%) because only one
of three services was failing; the detector sees the aggregate, which is
the honest number for "how broken is the system", and per-service detection
now reports the `api`-only view alongside it. Throughput is from my machine
and varies run to run; parsing is the bottleneck, detection is trivial.

43 tests cover both log formats, malformed input, gap filling, the
baseline-contamination regression, flat-baseline silence, tiny-window
guards, cold start, two separate spikes, the planted spike end to end,
config precedence and validation, SQLite persistence with filtering and
pagination, every API route including error statuses, CLI subcommands and
the legacy one-shot form, and structured logging output.

## Design decisions and tradeoffs

- **Z-score on error rate, not count.** Traffic ramps change counts without
  anything being broken. Rate is the signal; the volume guards keep small
  windows from crying wolf.
- **SQLite, one connection per operation** (one locked connection for
  `:memory:`). At this scale a pool is ceremony; per-operation connections
  are thread-safe under `ThreadingHTTPServer` by construction.
- **Socket-free API layer.** `handle_request` is a pure function of
  (method, path, query, body). I get full route coverage in milliseconds
  with no ports, and the socket wrapper has almost no logic to get wrong.
- **Typed errors** (`ConfigError`, `ValidationError`, `NotFoundError`,
  `StorageError`) map cleanly to CLI exit code 2 and HTTP 400/404.

## Limitations

- Synthetic demo data. Real logs have deploys, traffic ramps, and daily
  seasonality; a 10-window baseline will flag a Monday-morning ramp if the
  error *rate* moves with it. Rate (not count) helps, but this is not a
  replacement for a real observability stack.
- Detection delay is bounded by window size: with 60s windows you learn
  about a spike up to a minute late, and the demo's 0s delay is because
  the spike aligns to a window boundary.
- Analysis is batch over a submitted file/body, not a tailing daemon.
  Wiring it to a log shipper is the caller's job.
- No alerting integrations and no API authentication. It stores incidents
  and serves them; wiring that to Slack/PagerDuty, and putting auth in
  front, is deliberately left to whoever deploys it.

## Roadmap

- Streaming mode: tail a file or accept chunked posts, emit incidents as
  windows close instead of after the whole input.
- Seasonality-aware baseline (same window yesterday) once there is stored
  history to learn from.
- Webhook notification on new critical incidents, with the same
  socket-free testability trick.
