# Changelog

## 0.2.0

- Layered architecture: service layer over the original parser/detector
  core, SQLite repository, socket-free API layer with http.server wrapper.
- Per-service detection and per-service error summaries.
- Incident severity labels (minor/major/critical).
- HTTP API: `/health`, `/metrics`, `POST /analyze`, paginated/filterable
  `/incidents` and `/runs`.
- CLI subcommands (`analyze`, `incidents`, `runs`, `seed`, `serve`,
  `demo`); legacy one-shot file/stdin form kept.
- Config from env vars or JSON file, validated at startup; typed errors;
  structured JSON logging.
- Dockerfile, docker-compose, Makefile, `.env.example`, docs.
- Tests: 13 -> 43.

## 0.1.0

- Streaming parser (JSON lines and plain), windowed z-score detector with
  baseline-contamination guard, planted-spike demo, CI.
