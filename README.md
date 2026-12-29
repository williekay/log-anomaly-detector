# Log Anomaly Detector

I wanted the smallest honest version of "tell me when errors spike": parse
logs as a stream, bucket them into one-minute windows, and flag windows
whose error rate is a statistical outlier against a rolling baseline. No
ML, no training data, nothing I cannot explain in one paragraph to whoever
gets paged.

Python 3.11+, standard library only.

## How it works

```
  log lines --> parser (JSON lines or plain "ts LEVEL service msg")
            --> 60s windows (total, errors, errors by service; gaps filled)
            --> z-score vs trailing baseline of *normal* windows
            --> consecutive flagged windows merge into one incident
```

Details that matter:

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
- Incidents name the top erroring service, peak error rate, and peak
  z-score, because "something spiked" is not actionable.

## Quickstart

```bash
python scripts/demo.py                          # planted-spike demo
PYTHONPATH=src python -m log_anomaly_detector app.log   # exit 1 if incident
cat app.log | PYTHONPATH=src python -m log_anomaly_detector
PYTHONPATH=src python -m unittest discover -s tests -v
```

Tuning lives in `DetectorConfig`: window size, baseline length, z
threshold (default 3.0), minimum errors, minimum error rate.

## Demo, measured

The demo generates its own logs so ground truth is known: 60 minutes at 120
events/minute across three services, about 1% baseline errors, then a
planted spike at minutes 40-46 where `api` jumps to about 45% errors, plus
2 malformed lines. Seeded, so it reproduces exactly. Real output:

```
Generated 7202 log lines over 60 minutes (planted spike 10:40-10:46 UTC, service api)
Parsed 7200 events, skipped 2 malformed lines
Bucketed into 60 one-minute windows
Baseline error rate (first 35 min): 0.81%
Incidents detected: 1
  10:40-10:46 UTC, 6 windows, peak error rate 20.0%, peak z-score 26.6, 118 errors, top service api, detection delay 0s after spike start
Throughput: 7200 events in 48.3 ms (148,950 events/sec)
Result: planted spike detected as one incident, no false alarms.
```

All 6 spike windows detected as one incident, zero false alarms in the
other 54 minutes. Peak window error rate is 20% (not 45%) because only one
of three services was failing; the detector sees the aggregate, which is
the honest number for "how broken is the system". Throughput is from my
machine and will vary; parsing is the bottleneck, detection is trivial.

13 tests cover both log formats, malformed input, gap filling, the
baseline-contamination regression, flat-baseline silence, tiny-window
guards, cold start, two separate spikes, and the planted spike end to end.

## Limitations

- Synthetic demo data. Real logs have deploys, traffic ramps, and daily
  seasonality; a 10-window baseline will flag a Monday-morning ramp if the
  error *rate* moves with it. Rate (not count) helps, but this is not a
  replacement for a real observability stack.
- Detection delay is bounded by window size: with 60s windows you learn
  about a spike up to a minute late, and the demo's 0s delay is because
  the spike aligns to a window boundary.
- One aggregate detector, not per-service. A small service failing at 100%
  can hide inside a healthy aggregate; per-service windows are the obvious
  next step.
- No alerting integrations. It prints incidents and sets an exit code;
  wiring that to Slack/PagerDuty is deliberately left to the caller.
