# Architecture

Layers, outside in. Dependencies point inward only.

| Layer | Modules | Knows about |
|---|---|---|
| Interface | `cli.py`, `api.py`, `server.py` | HTTP shapes, argparse, exit codes |
| Service | `service.py` | Composing parser + detector + repository |
| Domain core | `parser.py`, `detector.py`, `synth.py` | Log formats, windows, z-scores |
| Storage | `storage.py` | SQLite schema, pagination, filtering |
| Cross-cutting | `config.py`, `errors.py`, `logging_setup.py` | Env/file config, typed errors, JSON logs |

## Detector invariants

1. Flagged windows never enter the baseline (regression-tested).
2. A window flags only if z-score, minimum errors, and minimum error
   rate all pass.
3. Fewer than `min_baseline_windows` normal windows means no scoring.
4. Consecutive flagged windows merge into one incident.
5. Malformed lines are counted in `ParseStats`, never raised.

## Storage notes

`runs` records each analysis (source, parsed/skipped counts, window and
incident counts). `incidents` stores the merged incident with severity.
File databases open one connection per operation; `:memory:` keeps a
single locked connection because the database lives inside it.
