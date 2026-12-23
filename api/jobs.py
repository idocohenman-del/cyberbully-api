"""Background work: the guardians' daily summary push, the quiet/school-hours catch-up
push, protection-health pushes (Round 3) and data retention.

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
from .devices import health_push, protection_state
from .i18n import t
from .models import Alert, DeviceToken, Family, User, real_alerts
from .policy import catchup_due, digest_due, hold_reason, weekly_due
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
                                       Alert.timestamp < now, real_alerts()).all())
        rows = [a for a in rows if (a.status or "") != "false_positive"]
        plain = [{"child_id": a.child_id,
                  "categories": [c for c in (a.categories or "bullying").split(",") if c],
                  "severity": a.severity or 2, "timestamp": as_utc(a.timestamp),
                  "status": a.status or ("seen" if a.is_read else "new")} for a in rows]
        names = children_names(db, fam)
        fam.last_digest_at = now
        if plain:
            # each guardian gets the summary in their own language
            def text(lang, plain=plain, names=names, s=s):
                d = build_digest(plain, names, s, lang)
                return d["title"], d["body"]
            if push_to_guardians(db, fam, text):
                sent += 1
    db.commit()
    if sent:
        log.info("digest: sent to %d families", sent)
    return sent


CATCHUP_SPAN = timedelta(hours=24)


def send_catchups(db: Session, now=None) -> int:
    """Round 3. Alerts held back by quiet hours or school hours (push_decision='deferred',
    severity >= 2) get ONE summary push as soon as the window ends, instead of waiting for
    the daily summary (or never arriving, if the family has none). Urgent ones were never
    held. Returns how many families got a catch-up."""
    from .routers.alerts import push_to_guardians
    now = as_utc(now) or utcnow()
    sent = 0
    for fam in db.query(Family).filter(Family.settings.isnot(None)).all():
        s = family_settings(fam)
        if not catchup_due(now, s):
            continue
        since = max(as_utc(fam.last_catchup_at) or now - CATCHUP_SPAN, now - CATCHUP_SPAN)
        rows = (db.query(Alert)
                .filter(Alert.family_id == fam.id, Alert.push_decision == "deferred",
                        Alert.severity >= 2, Alert.timestamp >= since, Alert.timestamp < now,
                        real_alerts()).all())
        rows = [a for a in rows if (a.status or "new") == "new"]     # already looked at = no push
        if not rows:
            continue
        plain = [{"child_id": a.child_id,
                  "categories": [c for c in (a.categories or "bullying").split(",") if c],
                  "severity": a.severity or 2, "status": "new"} for a in rows]
        names = children_names(db, fam)

        def text(lang, plain=plain, names=names):
            d = build_digest(plain, names, lang=lang)
            n = d["total"]
            title = (t(lang, "While notifications were paused: 1 alert") if n == 1 else
                     t(lang, "While notifications were paused: {n} alerts", n=n))
            return title, d["body"]
        if push_to_guardians(db, fam, text):
            sent += 1
            for a in rows:
                a.push_decision = "caught_up"
        fam.last_catchup_at = now
    db.commit()
    if sent:
        log.info("catch-up: sent to %d families", sent)
    return sent


def send_health_alerts(db: Session, now=None) -> int:
    """Round 3. Tell guardians once when a child's phone stops protecting: notification
    access switched off, or no report for over a day. Never during quiet hours (not
    urgent; the next run after quiet hours sends it). Returns pushes sent."""
    from .routers.alerts import push_to_guardians
    now = as_utc(now) or utcnow()
    sent = 0
    fams = {}
    for dev in (db.query(DeviceToken)
                .filter(DeviceToken.revoked_at.is_(None), DeviceToken.last_heartbeat_at.isnot(None)).all()):
        state = protection_state({"last_heartbeat_at": dev.last_heartbeat_at,
                                  "notification_access": dev.notification_access,
                                  "listener_connected": dev.listener_connected,
                                  "battery_exempt": dev.battery_exempt, "queued": dev.queued}, now)["state"]
        what = health_push(state, dev.health_notified_state, dev.last_heartbeat_at, now)
        if not what:
            continue
        if dev.family_id not in fams:
            fams[dev.family_id] = db.query(Family).filter(Family.id == dev.family_id).first()
        fam = fams[dev.family_id]
        if fam is None:
            continue
        s = family_settings(fam)
        if not s.get("health_alerts", True) or hold_reason(now, s) == "quiet_hours":
            continue
        child = db.query(User).filter(User.id == dev.child_id).first()
        first = child.first_name if child else None

        def text(lang, first=first, what=what):
            name = first or t(lang, "your child")
            body = (t(lang, "Notification access was turned off on {name}'s phone, so messages are not "
                            "being checked.", name=name) if what == "off" else
                    t(lang, "{name}'s phone has not checked in for over a day. It may be off, offline, "
                            "or the app was removed.", name=name))
            return t(lang, "Protection may be off"), body
        # data: the app opens this child's protection history when the push is tapped
        if push_to_guardians(db, fam, text,
                             data={"type": "protection", "child_id": dev.child_id, "state": what}):
            sent += 1
        dev.health_notified_state = what
    db.commit()
    return sent


WEEK = timedelta(days=7)


def weekly_push_text(lang, total: int, high: int) -> tuple:
    """(title, body) of the weekly summary push. Counts only, never names or text."""
    if total == 0:
        body = t(lang, "This week: no alerts — tap for the summary")
    elif high == 0:
        body = (t(lang, "This week: 1 alert — tap for the summary") if total == 1 else
                t(lang, "This week: {n} alerts — tap for the summary", n=total))
    elif total == 1:
        body = t(lang, "This week: 1 alert (high risk) — tap for the summary")
    else:
        body = t(lang, "This week: {n} alerts ({m} high risk) — tap for the summary", n=total, m=high)
    return t(lang, "Weekly summary"), body


def send_weekly_summaries(db: Session, now=None) -> int:
    """Night server5. Families that switched on `weekly_summary` get one push a week on
    `weekly_day` at `digest_hour` (their local time): the last 7 days' alert count and how
    many were high risk. Sent even for a quiet week (reassurance; the family opted in).
    Held while quiet/school hours hold pushes (it goes out after them, within 36 h).
    data = {"type": "weekly"}: the app opens the weekly report. Returns families pushed."""
    from .routers.alerts import push_to_guardians
    now = as_utc(now) or utcnow()
    sent = 0
    for fam in db.query(Family).filter(Family.settings.isnot(None)).all():
        s = family_settings(fam)
        if not weekly_due(now, s, as_utc(fam.last_weekly_at)):
            continue
        rows = (db.query(Alert).filter(Alert.family_id == fam.id, Alert.timestamp >= now - WEEK,
                                       Alert.timestamp < now, real_alerts()).all())
        rows = [a for a in rows if (a.status or "") != "false_positive"]
        total, high = len(rows), sum(1 for a in rows if (a.severity or 0) >= 3)
        fam.last_weekly_at = now        # once per week even if no guardian has a device yet
        if push_to_guardians(db, fam, lambda lang, n=total, m=high: weekly_push_text(lang, n, m),
                             data={"type": "weekly"}):
            sent += 1
    db.commit()
    if sent:
        log.info("weekly: sent to %d families", sent)
    return sent


def run_jobs_once() -> None:
    from .database import SessionLocal
    from .ops import maybe_log_ops
    from .retention import purge_expired
    db = SessionLocal()
    try:
        maybe_log_ops(db)      # once a day: disk / db size / counts (never raises)
        send_due_digests(db)
        send_weekly_summaries(db)
        send_catchups(db)
        send_health_alerts(db)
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
