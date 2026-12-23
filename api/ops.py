"""One-line health snapshot for the daily check-up (Render logs).

    ops: disk_used_pct=NN db_bytes=N model_dir=<name> users=N alerts_30d=N

Logged once at startup and then once a day from the background jobs. Counts only:
no emails, names, ids or message text.
"""
import logging
import os
import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from .timeutil import as_utc, utcnow

log = logging.getLogger("api.ops")

OPS_EVERY = timedelta(hours=24)
_last_logged = [None]     # aware UTC datetime of the last ops line (one process on Render)


def db_path():
    """The SQLite file, or None for another database."""
    from .database import DATABASE_URL
    if DATABASE_URL.startswith("sqlite:///"):
        return Path(DATABASE_URL[len("sqlite:///"):]).expanduser().resolve()
    return None


def snapshot(db: Session, now=None) -> dict:
    """The numbers behind the ops line. -1 = could not be measured (never raises)."""
    from .classifier import _MODEL_DIR
    from .models import Alert, User, real_alerts
    now = as_utc(now) or utcnow()
    path = db_path()
    disk_pct, db_bytes = -1, -1
    try:
        usage = shutil.disk_usage(str(path.parent if path else Path.cwd()))
        disk_pct = round(100 * usage.used / usage.total) if usage.total else -1
    except OSError:
        pass
    try:
        db_bytes = os.path.getsize(path) if path else -1
    except OSError:
        db_bytes = 0 if path else -1      # no file yet
    try:
        users = db.query(User).count()
        alerts = db.query(Alert).filter(Alert.timestamp >= now - timedelta(days=30), real_alerts()).count()
    except Exception:   # never break startup or the jobs for a log line
        users, alerts = -1, -1
    return {"disk_used_pct": disk_pct, "db_bytes": db_bytes, "model_dir": Path(str(_MODEL_DIR)).name,
            "users": users, "alerts_30d": alerts}


def ops_line(db: Session, now=None) -> str:
    s = snapshot(db, now)
    return ("ops: disk_used_pct={disk_used_pct} db_bytes={db_bytes} model_dir={model_dir} "
            "users={users} alerts_30d={alerts_30d}".format(**s))


def log_ops(db: Session, now=None) -> str:
    """Log the ops line now (startup). Returns it."""
    now = as_utc(now) or utcnow()
    line = ops_line(db, now)
    log.info(line)
    _last_logged[0] = now
    return line


def maybe_log_ops(db: Session, now=None):
    """From the background jobs: log the line if the last one is a day old. Returns the
    line, or None when it was not due."""
    now = as_utc(now) or utcnow()
    last = _last_logged[0]
    if last is not None and now - last < OPS_EVERY:
        return None
    return log_ops(db, now)
