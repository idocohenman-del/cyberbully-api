"""Background work: the guardians' daily summary push and data retention.

main.py runs run_jobs_once() every JOBS_INTERVAL_SECONDS in a daemon thread
(BACKGROUND_JOBS=0 turns it off). Render runs one process, so there is one loop; with
several workers each would send the digest, so keep WEB_CONCURRENCY=1 or move this to
a Render cron job calling `python -m api.jobs`.
"""
import logging
import os
import threading
from datetime import timedelta

from sqlalchemy.orm import Session

from .access import children_names, family_settings
from .models import Alert, Family
from .policy import digest_due
from .reports import build_digest
from .timeutil import as_utc, utcnow

log = logging.getLogger(__name__)

JOBS_INTERVAL_SECONDS = int(os.getenv("JOBS_INTERVAL_SECONDS", "600"))
MAX_DIGEST_SPAN = timedelta(days=7)


def send_due_digests(db: Session, now=None) -> int:
    """Push the daily summary to families whose digest hour has passed today. Returns
    how many families got one. Families with no alerts get no push (no noise)."""
    from .routers.alerts import push_to_guardians   # late import: routers import this package
    now = as_utc(now) or utcnow()
    sent = 0
    for fam in db.query(Family).filter(Family.settings.isnot(None)).all():
        s = family_settings(fam)
        last = as_utc(fam.last_digest_at)
        if not digest_due(now, s, last):
            continue
        since = max(last or now - timedelta(hours=24), now - MAX_DIGEST_SPAN)
        rows = (db.query(Alert).filter(Alert.family_id == fam.id, Alert.timestamp >= since,
                                       Alert.timestamp < now).all())
        rows = [a for a in rows if (a.status or "") != "false_positive"]
        digest = build_digest([{"child_id": a.child_id,
                                "categories": [c for c in (a.categories or "bullying").split(",") if c],
                                "severity": a.severity or 2,
                                "status": a.status or ("seen" if a.is_read else "new")} for a in rows],
                              children_names(db, fam))
        fam.last_digest_at = now
        if digest["total"]:
            if push_to_guardians(db, fam, digest["title"], digest["body"]):
                sent += 1
    db.commit()
    if sent:
        log.info("digest: sent to %d families", sent)
    return sent


def run_jobs_once() -> None:
    from .database import SessionLocal
    from .retention import purge_expired
    db = SessionLocal()
    try:
        send_due_digests(db)
        purge_expired(db)
    except Exception:
        log.exception("background job failed")
        db.rollback()
    finally:
        db.close()


def start_background_jobs() -> threading.Event:
    """Returns an Event; set() it to stop the loop."""
    stop = threading.Event()
    if os.getenv("BACKGROUND_JOBS", "1") == "0":
        return stop

    def loop():
        while not stop.wait(JOBS_INTERVAL_SECONDS):
            run_jobs_once()

    threading.Thread(target=loop, name="cbg-jobs", daemon=True).start()
    log.info("background jobs every %ds (digest + retention)", JOBS_INTERVAL_SECONDS)
    return stop


if __name__ == "__main__":     # for a cron job: python -m api.jobs
    logging.basicConfig(level=logging.INFO)
    run_jobs_once()
