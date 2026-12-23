import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from sqlalchemy import text, inspect
from .database import engine, Base
from .routers import account, alerts, auth, checkins, classify, devices, family, family_admin, reports
from . import classifier as _classifier

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)


# Columns added after the first release. SQLite has no ALTER ... IF NOT EXISTS,
# so add whatever is missing. (A real migration tool is the next step if the
# app moves off SQLite.)
_NEW_COLUMNS = {
    "users": [("first_name", "VARCHAR"), ("last_name", "VARCHAR"), ("id_number", "VARCHAR"),
              ("id_last3", "VARCHAR")],
    "registered_children": [("id_last3", "VARCHAR")],
    "alerts": [("sender", "VARCHAR"), ("sender_key", "VARCHAR"), ("categories", "VARCHAR"),
               ("severity", "INTEGER"), ("repeated", "BOOLEAN"), ("pushed", "BOOLEAN"),
               # v3: status workflow, guardian note, per-category scores
               ("status", "VARCHAR"), ("status_changed_at", "DATETIME"), ("guardian_note", "VARCHAR"),
               ("scores", "VARCHAR")],
}
# v3 (new tables refresh_tokens, family_guardians, audit_log, model_feedback and
# checkins come from create_all; these are the new columns on existing tables)
_NEW_COLUMNS["users"] += [("token_version", "INTEGER")]
_NEW_COLUMNS.setdefault("alerts", []).append(("pushed_at", "DATETIME"))
_NEW_COLUMNS["families"] = [("settings", "VARCHAR"), ("last_digest_at", "DATETIME"),
                            ("guardian_invite_hash", "VARCHAR"), ("guardian_invite_expires", "DATETIME")]

# Round 3 (new table device_tokens comes from create_all)
_NEW_COLUMNS["alerts"] += [("push_decision", "VARCHAR")]
_NEW_COLUMNS["families"] += [("last_catchup_at", "DATETIME")]
# Night round: test alerts from the child's "Test protection" button
_NEW_COLUMNS["alerts"] += [("is_test", "BOOLEAN")]
# Hebrew: the language each user's pushes are written in ("en"/"he"; NULL = English)
_NEW_COLUMNS["users"] += [("language", "VARCHAR")]
# Night server5: when the weekly summary push last went out
_NEW_COLUMNS["families"] += [("last_weekly_at", "DATETIME")]

# Indexes that create_all() does not add to tables that already exist.
_NEW_INDEXES = [
    ("ix_family_members_child_id", "family_members", "child_id"),
    ("ix_family_members_family_id", "family_members", "family_id"),
    ("ix_alerts_child_id", "alerts", "child_id"),
    # Night server5: the hot queries. GET /alerts, digest, weekly, reports and insights all
    # filter alerts on family_id + a time range; check-ins likewise, and per child for the
    # daily limit / pending list; the protection-health job reads devices per child.
    ("ix_alerts_family_ts", "alerts", "family_id, timestamp"),
    ("ix_alerts_child_ts", "alerts", "child_id, timestamp"),
    ("ix_checkins_family_created", "checkins", "family_id, created_at"),
    ("ix_checkins_child_created", "checkins", "child_id, created_at"),
    ("ix_device_tokens_child_id", "device_tokens", "child_id"),
]


def index_statements(has_table) -> list:
    """CREATE INDEX IF NOT EXISTS for every _NEW_INDEXES entry whose table exists.
    Idempotent: safe on every start (tests/test_night5.py runs it twice)."""
    return [f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({cols})"
            for name, table, cols in _NEW_INDEXES if has_table(table)]


def _migrate_db():
    inspector = inspect(engine)
    with engine.connect() as conn:
        for table, cols in _NEW_COLUMNS.items():
            if not inspector.has_table(table):
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for col, type_ in cols:
                if col not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {type_}"))
                    log.info("Migration: added column %s.%s", table, col)
        for stmt in index_statements(inspector.has_table):
            conn.execute(text(stmt))
        conn.commit()

    # Replace any ID numbers still stored in clear with their HMAC.
    from .database import SessionLocal
    from .models import RegisteredChild, User
    from .security import id_hash, id_last3, is_hashed
    db = SessionLocal()
    try:
        n = 0
        for row in list(db.query(User).all()) + list(db.query(RegisteredChild).all()):
            if row.id_number and not is_hashed(row.id_number):
                row.id_last3 = id_last3(row.id_number)
                row.id_number = id_hash(row.id_number)
                n += 1
        db.commit()
        if n:
            log.info("Migration: hashed %d stored ID numbers", n)
        from .routers.alerts import purge_old_alerts
        purge_old_alerts(db)
        from .ops import log_ops       # daily check-up line (counts only)
        log_ops(db)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _migrate_db()
    log.info("Database tables ready.")
    from .jobs import start_background_jobs
    stop_jobs = start_background_jobs()

    try:
        _classifier._get_predictor()
        log.info("Model loaded and ready.")
    except Exception as exc:  # keep auth/family/alerts up; /health shows model_ready=false
        log.warning("Model not loaded at startup: %s", exc)

    yield
    stop_jobs.set()


app = FastAPI(
    title="CyberBullying Guard API",
    description="Backend for the child/guardian cyberbullying detection app",
    version="0.5.0",
    lifespan=lifespan,
)

from . import errors as _errors   # noqa: E402
from .bodylimit import BodySizeLimit  # noqa: E402
_errors.install(app)              # ApiError -> {"detail": ..., "code": ...}
app.add_middleware(BodySizeLimit)  # 413 for bodies over MAX_BODY_BYTES (1 MB)

app.include_router(auth.router)
app.include_router(classify.router)
app.include_router(family.router)
app.include_router(alerts.router)
app.include_router(account.router)
app.include_router(family_admin.router)
app.include_router(checkins.router)
app.include_router(reports.router)
app.include_router(devices.router)


@app.get("/health", tags=["meta"])
def health():
    return {
        "status":      "ok",
        "model_ready": _classifier.is_model_ready(),
        "model_source": _classifier.model_source(public=True),
    }
