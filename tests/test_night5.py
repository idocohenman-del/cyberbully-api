"""Night round server5: ops line, machine error codes, weekly summary, security pass, indexes."""
import logging
import re
from datetime import timedelta

import pytest

from api import ops
from api.models import Alert
from api.timeutil import utcnow
from directlib import family_with_child, monitor, register, verdict


# ── 1. ops line ──────────────────────────────────────────────────────────────

OPS_RE = re.compile(r"^ops: disk_used_pct=(-?\d+) db_bytes=(-?\d+) model_dir=(\S+) "
                    r"users=(-?\d+) alerts_30d=(-?\d+)$")


def test_ops_line_format_and_counts(srv):
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult"))
    monitor(srv, f["k"], "u r dumb")
    line = srv.run(ops.ops_line)
    m = OPS_RE.match(line)
    assert m, line
    pct, size, model, users, alerts = m.groups()
    assert 0 <= int(pct) <= 100
    assert int(size) >= 0
    assert model == "no-model"                       # MODEL_DIR's folder name only, never a path
    assert int(users) == 2 and int(alerts) == 1


def test_ops_line_has_no_personal_data(srv):
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult"))
    monitor(srv, f["k"], "secret words here")
    line = srv.run(ops.ops_line)
    for bad in ("@", "example.com", "secret", f["g_id"], f["k_id"], f["family_id"], "/"):
        assert bad not in line


def test_ops_alerts_30d_leaves_out_old_and_test_alerts(srv):
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult"))
    monitor(srv, f["k"], "one")
    monitor(srv, f["k"], "two", sender="x")
    a, b = srv.rows(Alert)
    srv.set(Alert, a.id, timestamp=utcnow() - timedelta(days=31))
    srv.set(Alert, b.id, is_test=True)
    assert srv.run(ops.snapshot)["alerts_30d"] == 0


def test_ops_logged_once_a_day(srv, caplog):
    ops._last_logged[0] = None
    now = utcnow()
    with caplog.at_level(logging.INFO, logger="api.ops"):
        assert srv.run(ops.maybe_log_ops, now) is not None
        assert srv.run(ops.maybe_log_ops, now + timedelta(hours=23)) is None
        assert srv.run(ops.maybe_log_ops, now + timedelta(hours=24, minutes=1)) is not None
    lines = [r.getMessage() for r in caplog.records if r.name == "api.ops"]
    assert len(lines) == 2 and all(OPS_RE.match(x) for x in lines)


def test_ops_runs_from_the_background_jobs(srv, monkeypatch, caplog):
    from api import jobs
    ops._last_logged[0] = None
    with caplog.at_level(logging.INFO, logger="api.ops"):
        jobs.run_jobs_once()
        jobs.run_jobs_once()
    assert len([r for r in caplog.records if r.name == "api.ops"]) == 1


def test_ops_snapshot_never_raises(srv, monkeypatch):
    def boom(*a, **k):
        raise OSError("no disk")
    monkeypatch.setattr(ops.shutil, "disk_usage", boom)
    monkeypatch.setattr(ops, "db_path", lambda: None)
    s = srv.run(ops.snapshot)
    assert s["disk_used_pct"] == -1 and s["db_bytes"] == -1
