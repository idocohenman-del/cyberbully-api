import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from sqlalchemy import text, inspect
from .database import engine, Base
from .routers import auth, classify, family, alerts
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
               ("severity", "INTEGER"), ("repeated", "BOOLEAN"), ("pushed", "BOOLEAN")],
}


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
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _migrate_db()
    log.info("Database tables ready.")

    try:
        _classifier._get_predictor()
        log.info("Model loaded and ready.")
    except Exception as exc:  # keep auth/family/alerts up; /health shows model_ready=false
        log.warning("Model not loaded at startup: %s", exc)

    yield


app = FastAPI(
    title="CyberBullying Guard API",
    description="Backend for the child/guardian cyberbullying detection app",
    version="0.3.0",
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(classify.router)
app.include_router(family.router)
app.include_router(alerts.router)


@app.get("/health", tags=["meta"])
def health():
    return {
        "status":      "ok",
        "model_ready": _classifier.is_model_ready(),
        "model_source": _classifier.model_source(public=True),
    }
