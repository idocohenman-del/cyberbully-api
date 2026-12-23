# Night round server5 (branch `night-server5`)

Baseline: origin/main 775e442, 445 passed / 3 skipped (fake stack, `python3 -m pytest -q`).

| # | Item | What changed | Tests |
|---|---|---|---|
| 1 | Ops line | New `api/ops.py`: `ops: disk_used_pct=NN db_bytes=N model_dir=<name> users=N alerts_30d=N` (counts only; `shutil.disk_usage` on the DB folder; -1 = not measurable, never raises). Logged at startup (`_migrate_db`) and once a day from `run_jobs_once` (first step, so a failing job cannot skip it). | `tests/test_night5.py` (6): format, no personal data, old/test alerts excluded, once-a-day, runs from jobs, never raises. 451 passed / 3 skipped |
