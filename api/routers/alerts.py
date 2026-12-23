"""
Alerts.

The child's phone sends every message notification to POST /alerts/monitor.
The SERVER classifies it, decides whether it is bullying, and only then stores
an alert and notifies the guardians. Nothing the phone says about the result is
trusted. Safe messages are never stored.

v3: the family's settings (api/policy.py) decide which apps are checked, how
sensitive each category is, quiet hours and "urgent only" mode. Severity 3
always pushes at once. Every guardian of the family gets the push.
"""
import json
import logging
import re
from collections import OrderedDict
from datetime import timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from ..errors import ApiError, model_unavailable
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .. import classifier
from ..access import (RETENTION_DAYS, audit,  # noqa: F401  (RETENTION_DAYS: old import path)
                      child_membership, children_names, family_of_guardian,
                      family_settings, guardians_of)
from ..database import get_db
from ..coach import coach as build_coach
from ..dependencies import child_device_auth, get_current_user
from ..devices import clamp_posted_at
from ..explain import explain_alert
from ..fcm import send_push
from ..i18n import get_lang, localized, t, user_lang
from ..models import Alert, Family, ModelFeedback, User, real_alerts
from ..policy import apply_policy, push_decision, should_monitor_app
from ..reports import build_digest, sender_stats
from ..retention import purge_expired
from ..schemas import (AlertCreateRequest, AlertHelpRequest, AlertResponse, AlertStatusUpdate,
                       MonitorBatchRequest, MonitorRequest)
from ..security import rate_limit
from ..timeutil import as_utc, parse_iso, utcnow

log = logging.getLogger(__name__)
router = APIRouter(prefix="/alerts", tags=["alerts"])

MAX_STORED_CHARS = 280
PUSH_COOLDOWN = timedelta(minutes=5)
REPEAT_WINDOW = timedelta(hours=24)
REPEAT_COUNT = 3          # this many flagged messages from one sender in 24h → escalate
STATUSES = ("new", "seen", "resolved", "false_positive")

LABELS = {
    "insult": "insults", "exclusion": "exclusion", "threat": "a threat",
    "sexual": "sexual harassment", "self_harm": "self-harm pressure",
    "identity_hate": "hate speech", "bullying": "bullying",
}


def _sender_key(sender: str | None) -> str | None:
    if not sender:
        return None
    # Keep "group: person" whole so two kids in one group chat aren't counted as one sender.
    key = re.sub(r"\s*\(\d+ (?:new )?messages?\)", "", sender).strip().lower()
    return key[:80] or None


def purge_old_alerts(db: Session) -> int:
    """Kept for main.py; now also purges check-ins, audit, feedback and old sessions."""
    return purge_expired(db)["alerts"]


def push_to_guardians(db: Session, family: Family, title, body: str = None, data: dict = None) -> int:
    """One push per guardian device of the family. Returns how many were sent.
    `title` is a str (with `body`) or a callable lang -> (title, body): each guardian gets
    the push in their own stored language (users.language, None = English).
    `data` = what the app opens when the push is tapped (ids only, never text)."""
    render, texts = localized(title, body), {}
    sent, seen = 0, set()
    for g in guardians_of(db, family):
        if g.fcm_token and g.fcm_token not in seen:
            seen.add(g.fcm_token)
            lang = user_lang(g)
            if lang not in texts:
                texts[lang] = render(lang)
            g_title, g_body = texts[lang]
            if data:
                r = send_push(g.fcm_token, g_title, g_body, data=data)
            else:
                r = send_push(g.fcm_token, g_title, g_body)
            if r == "unregistered":         # dead token: forget it, and it was not delivered
                g.fcm_token = None
                continue
            sent += 1
    return sent


def alert_push_text(lang, child_name, flagged, severity: int, repeated: bool, source_app) -> tuple:
    """(title, body) of the push for one new alert, in `lang`. No message text."""
    labels = [t(lang, LABELS.get(c, c)) for c in flagged[:2]]
    what = labels[0] if len(labels) == 1 else t(lang, "{a} and {b}", a=labels[0], b=labels[1])
    title = t(lang, "URGENT: Cyberbullying alert" if severity >= 3 else "Cyberbullying alert")
    name = child_name or t(lang, "Your child")
    if source_app:
        tmpl = "{name} received {what} (repeatedly) on {app}" if repeated else "{name} received {what} on {app}"
        return title, t(lang, tmpl, name=name, what=what, app=source_app)
    tmpl = "{name} received {what} (repeatedly) on an app" if repeated else "{name} received {what} on an app"
    return title, t(lang, tmpl, name=name, what=what)


def _status(a: Alert) -> str:
    return a.status or ("seen" if a.is_read else "new")


def _scores(a: Alert) -> dict:
    try:
        v = json.loads(a.scores) if a.scores else {}
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _cats(a: Alert) -> list:
    return [c for c in (a.categories or "bullying").split(",") if c]


def process_message(db: Session, child: User, text: str, source_app: str | None,
                    sender: str | None, at=None) -> dict:
    """Classify one message and, if it is harmful, store + notify. Returns the verdict.
    `at` = when the phone saw the message (batch sends can be late); default now."""
    member = child_membership(db, child)
    family = db.query(Family).filter(Family.id == member.family_id).first()
    settings = family_settings(family)

    if not should_monitor_app(source_app, settings):
        # The guardian switched this app off: don't classify, don't store.
        return {"flagged": False, "severity": 0, "skipped": "app_not_monitored"}

    try:
        result = classifier.classify(text)
    except FileNotFoundError as exc:
        log.warning("monitor: model unavailable: %s", exc)
        raise model_unavailable()

    verdict = apply_policy(result, settings)
    if not verdict["store"]:
        return {"flagged": False, "severity": verdict["severity"]}

    flagged, severity, borderline = verdict["flagged"], verdict["severity"], verdict["borderline"]
    key = _sender_key(sender)
    repeated = False
    if key and not borderline:
        since = utcnow() - REPEAT_WINDOW
        recent = (db.query(Alert)
                  .filter(Alert.child_id == child.id, Alert.sender_key == key, Alert.timestamp >= since,
                          or_(Alert.severity.is_(None), Alert.severity >= 2), real_alerts())
                  .count())
        if recent + 1 >= REPEAT_COUNT:
            repeated = True
            severity = min(3, severity + 1)

    alert = Alert(
        family_id=member.family_id, child_id=child.id,
        message_text=text[:MAX_STORED_CHARS], source_app=source_app,
        sender=(sender or None) and sender[:80], sender_key=key,
        prob_bully=result["prob_bully"], is_bullying=True,
        categories=",".join(flagged), severity=severity, repeated=repeated,
        status="new", scores=json.dumps(verdict["scores"]) if verdict["scores"] else None,
        timestamp=at or utcnow(),
    )
    db.add(alert)

    # High severity always pushes. Otherwise at most one push per child+app per 5 minutes,
    # and none during quiet hours / "urgent only" (those wait for the app and the daily summary).
    now = utcnow()
    recent_push = (db.query(Alert)
                   .filter(Alert.child_id == child.id, Alert.source_app == source_app,
                           Alert.pushed == True, Alert.pushed_at >= now - PUSH_COOLDOWN,  # noqa: E712
                           real_alerts())
                   # pushed_at, not timestamp: batch alerts carry the (older) time the phone saw them,
                   # so a late batch of N insults would otherwise send N pushes.
                   .first()) is not None
    decision = push_decision(severity, borderline, settings, now, recent_push)
    alert.push_decision = decision
    if decision == "now" and family:
        if alert.id is None:
            db.flush()                     # the push carries the alert id
        n = push_to_guardians(
            db, family,
            lambda lang: alert_push_text(lang, child.first_name, flagged, severity, repeated, source_app),
            data={"type": "alert", "alert_id": alert.id})
        alert.pushed = n > 0
        alert.pushed_at = now if n > 0 else None

    db.commit()
    log.info("alert stored: child=%s severity=%s categories=%s push=%s", child.id, severity,
             alert.categories, decision)
    return {"flagged": True, "severity": severity, "categories": flagged, "repeated": repeated,
            "alert_id": alert.id, "notified": decision}


@router.post("/monitor", dependencies=[Depends(rate_limit("monitor", 120, 60))])
def monitor(body: MonitorRequest, current_user: User = Depends(child_device_auth("monitor")),
            db: Session = Depends(get_db)):
    if current_user.role != "child":
        raise ApiError(403, "only child apps can send messages", "child_only")
    return process_message(db, current_user, body.text, body.source_app, body.sender)


# Phones resend a batch when the answer was lost (timeout after the server finished).
# Remember recent (child, client_id) verdicts so a resend does not store or push twice.
# One process on Render, so memory is enough; bounded, and holds no message text.
_SEEN_MAX = 5000
_seen: "OrderedDict[tuple, dict]" = OrderedDict()


def _remember(key: tuple, verdict: dict) -> None:
    _seen[key] = verdict
    _seen.move_to_end(key)
    while len(_seen) > _SEEN_MAX:
        _seen.popitem(last=False)


@router.post("/monitor/batch", dependencies=[Depends(rate_limit("monitor_batch", 40, 60))])
def monitor_batch(body: MonitorBatchRequest, current_user: User = Depends(child_device_auth("monitor")),
                  db: Session = Depends(get_db)):
    """Up to 50 queued messages in one request (one radio wake-up on the phone).
    Each item gets the same treatment as POST /alerts/monitor; `posted_at` (when the
    phone saw it, clamped to the last 24 h) becomes the alert time.

    If the model fails part-way, the items done so far are returned with
    `incomplete: true`; the phone keeps the rest and retries them. A resent client_id
    returns the earlier verdict instead of storing a duplicate."""
    if current_user.role != "child":
        raise ApiError(403, "only child apps can send messages", "child_only")
    child_membership(db, current_user)           # 400 "not linked" before any work
    results, now = [], utcnow()
    for item in body.items:
        key = (current_user.id, item.client_id)
        if key in _seen:
            results.append({"client_id": item.client_id, **_seen[key], "duplicate": True})
            continue
        try:
            at = clamp_posted_at(parse_iso(item.posted_at) if item.posted_at else None, now)
        except ValueError:
            at = now
        try:
            v = process_message(db, current_user, item.text, item.source_app, item.sender, at=at)
        except HTTPException as exc:
            if exc.status_code >= 500 and results:
                db.rollback()
                return {"results": results, "incomplete": True}
            raise
        _remember(key, v)
        results.append({"client_id": item.client_id, **v})
    return {"results": results, "incomplete": False}


@router.post("/help", status_code=201, dependencies=[Depends(rate_limit("help", 10, 600))])
def help_alias(body: AlertHelpRequest, current_user: User = Depends(child_device_auth("help")),
               db: Session = Depends(get_db)):
    """Alias of POST /checkins/help with kind="help" (the path the app's help sheet uses).
    Always pushes every guardian, whatever the settings. The note is never in the push."""
    from .checkins import record_signal
    return record_signal(db, current_user, "help", body.note)


TEST_APP = "CyberBully Guard test"
TEST_SAMPLE = "you are such a loser, nobody in class likes you"   # fixed, server-side only


@router.post("/test", status_code=201, dependencies=[Depends(rate_limit("alert_test", 6, 3600))])
def test_alert(current_user: User = Depends(child_device_auth("monitor")), db: Session = Depends(get_db),
               lang: str = Depends(get_lang)):
    """The child's "Test protection" button (one phone can check the whole chain).

    Uses the same credentials as the native sender (device token or access token), runs
    the model on a fixed sample (no text from the phone), and stores ONE clearly marked
    test alert (is_test) that every guardian is pushed about. Test alerts are left out of
    summaries, reports, repeat counts, push cooldowns and retraining feedback. Only the
    newest test alert of a child is kept."""
    if current_user.role != "child":
        raise ApiError(403, "only child apps can send a test", "child_only")
    member = child_membership(db, current_user)
    family = db.query(Family).filter(Family.id == member.family_id).first()
    model_ok, model_flagged = True, False
    try:
        result = classifier.classify(TEST_SAMPLE)
        model_flagged = bool(result.get("flagged"))
    except Exception:                      # model missing / failed: the rest still works
        log.exception("test alert: classifier failed")
        model_ok = False
    db.query(Alert).filter(Alert.child_id == current_user.id, Alert.is_test == True)  \
        .delete(synchronize_session=False)                                          # noqa: E712
    first = current_user.first_name
    now = utcnow()
    alert = Alert(
        family_id=member.family_id, child_id=current_user.id,
        # stored text, in the language of the child's phone (the guardian reads it in the app)
        message_text=t(lang, 'TEST: {name} pressed "Test protection". This is not a real message.',
                       name=first or t(lang, "Your child")),
        source_app=TEST_APP, sender=None, sender_key=None, prob_bully=0.0, is_bullying=True,
        categories="test", severity=1, repeated=False, status="new", scores=None,
        timestamp=now, is_test=True, push_decision="now")
    db.add(alert)
    db.flush()                             # the push carries the alert id
    n = push_to_guardians(
        db, family,
        lambda g_lang: (t(g_lang, "Test alert"),
                        t(g_lang, "{name}'s phone: protection is connected. This was only a test.",
                          name=first or t(g_lang, "Your child"))),
        data={"type": "alert", "alert_id": alert.id}) if family else 0
    alert.pushed = n > 0
    alert.pushed_at = now if n > 0 else None
    db.commit()
    return {"status": "sent", "alert_id": alert.id, "notified_guardians": n,
            "model_ok": model_ok, "model_flagged": model_flagged}


@router.post("", status_code=201, dependencies=[Depends(rate_limit("monitor", 120, 60))])
def create_alert(body: AlertCreateRequest, current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Kept for old app versions. Whatever they claim, the server re-classifies."""
    if current_user.role != "child":
        raise ApiError(403, "only child apps can send alerts", "child_only")
    app = (body.source_app or "").strip()[:60] or None
    verdict = process_message(db, current_user, body.message_text, app, None)
    return {"alert_id": verdict.get("alert_id"), "status": "created" if verdict["flagged"] else "ignored"}


def _guardian_family(db: Session, user: User) -> Family | None:
    return family_of_guardian(db, user)


def _to_response(a: Alert, names: dict) -> AlertResponse:
    # Built field by field: `categories` is stored as "a,b", and rows created before
    # v2 have NULL severity/repeated, which model_validate() would reject.
    return AlertResponse(
        id=a.id, child_id=a.child_id, child_first_name=names.get(a.child_id) or "Child",
        message_text=a.message_text, source_app=a.source_app, prob_bully=a.prob_bully,
        is_bullying=bool(a.is_bullying), categories=_cats(a),
        severity=a.severity or 2, sender=a.sender, repeated=bool(a.repeated),
        timestamp=a.timestamp, is_read=bool(a.is_read),
        status=_status(a), guardian_note=a.guardian_note, scores=_scores(a),
        is_test=bool(getattr(a, "is_test", False)),
    )


def _family_alert(db: Session, user: User, alert_id: str) -> tuple:
    family = _guardian_family(db, user)
    alert = family and db.query(Alert).filter(Alert.id == alert_id, Alert.family_id == family.id).first()
    if not alert:
        raise ApiError(404, "alert not found", "not_found")
    return family, alert


def _parse_when(value: Optional[str], name: str):
    if not value:
        return None
    try:
        return parse_iso(value)
    except ValueError:
        raise HTTPException(422, f"{name} must be an ISO 8601 date-time")


@router.get("", response_model=List[AlertResponse])
def get_alerts(status: Optional[str] = Query(None, description="comma list: new,seen,resolved,false_positive"),
               child_id: Optional[str] = None,
               since: Optional[str] = Query(None, description="ISO 8601; only alerts after this"),
               before: Optional[str] = Query(None, description="ISO 8601; for paging, pass the last timestamp"),
               min_severity: int = Query(0, ge=0, le=3),
               limit: int = Query(500, ge=1, le=500),
               current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Without query parameters this returns exactly what it always did (newest 500)."""
    family = _guardian_family(db, current_user)
    if not family:
        return []
    purge_old_alerts(db)
    q = db.query(Alert).filter(Alert.family_id == family.id, Alert.is_bullying == True)  # noqa: E712
    if child_id:
        q = q.filter(Alert.child_id == child_id)
    if min_severity:
        q = q.filter(or_(Alert.severity.is_(None), Alert.severity >= min_severity))
    s_since, s_before = _parse_when(since, "since"), _parse_when(before, "before")
    if s_since:
        q = q.filter(Alert.timestamp > s_since)
    if s_before:
        q = q.filter(Alert.timestamp < s_before)
    if status:
        wanted = [x.strip() for x in status.split(",") if x.strip()]
        bad = [x for x in wanted if x not in STATUSES]
        if bad:
            raise HTTPException(422, f"unknown status {bad[0]}; use {', '.join(STATUSES)}")
        conds = [Alert.status.in_(wanted)]
        # rows from before v3 have no status: is_read decides
        if "new" in wanted:
            conds.append((Alert.status.is_(None)) & (or_(Alert.is_read.is_(None), Alert.is_read == False)))  # noqa: E712
        if "seen" in wanted:
            conds.append((Alert.status.is_(None)) & (Alert.is_read == True))  # noqa: E712
        q = q.filter(or_(*conds))
    alerts = q.order_by(Alert.timestamp.desc()).limit(limit).all()
    names = children_names(db, family)
    missing = {a.child_id for a in alerts} - set(names)
    if missing:   # a child who was removed from the family: keep the name on old alerts
        names.update({u.id: u.first_name for u in db.query(User).filter(User.id.in_(list(missing))).all()})
    return [_to_response(a, names) for a in alerts]


@router.get("/digest")
def get_digest(hours: int = Query(24, ge=1, le=168),
               current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
               lang: str = Depends(get_lang)):
    """The same summary the daily push sends, for an in-app card. No message text."""
    family = _guardian_family(db, current_user)
    if not family:
        return build_digest([], {}, lang=lang) | {"since": None, "hours": hours}
    since = utcnow() - timedelta(hours=hours)
    rows = (db.query(Alert).filter(Alert.family_id == family.id, Alert.timestamp >= since,
                                   real_alerts()).all())
    # BUG-DIG-1: false alarms are left out, as in the daily push (the card and the push agree)
    rows = [a for a in rows if (a.status or "") != "false_positive"]
    digest = build_digest([_plain(a) for a in rows], children_names(db, family), lang=lang)
    return digest | {"since": since.isoformat(), "hours": hours}


@router.get("/senders")
def get_senders(days: int = Query(30, ge=1, le=90), child_id: Optional[str] = None,
                current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
                lang: str = Depends(get_lang)):
    """Per-sender counts and trend (last 7 days vs the 7 before). No message text."""
    family = _guardian_family(db, current_user)
    if not family:
        return []
    since = utcnow() - timedelta(days=days)
    q = db.query(Alert).filter(Alert.family_id == family.id, Alert.timestamp >= since,
                               Alert.sender_key.isnot(None), real_alerts(),
                               or_(Alert.status.is_(None), Alert.status != "false_positive"))
    if child_id:
        q = q.filter(Alert.child_id == child_id)
    return sender_stats([_plain(a) for a in q.all()], utcnow(), children_names(db, family), lang=lang)


def _plain(a: Alert) -> dict:
    return {"id": a.id, "child_id": a.child_id, "categories": _cats(a), "severity": a.severity or 2,
            "timestamp": as_utc(a.timestamp), "source_app": a.source_app, "sender": a.sender,
            "sender_key": a.sender_key, "status": _status(a), "repeated": bool(a.repeated)}


@router.get("/{alert_id}/explain")
def explain(alert_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
            lang: str = Depends(get_lang)):
    """Why this alert fired, in plain language. Does not quote the message."""
    _, a = _family_alert(db, current_user, alert_id)
    return explain_alert({"id": a.id, "categories": _cats(a), "scores": _scores(a),
                          "severity": a.severity or 2, "repeated": bool(a.repeated),
                          "prob_bully": a.prob_bully, "source_app": a.source_app, "sender": a.sender},
                         lang)


@router.get("/{alert_id}/coach")
def coach(alert_id: str, age_band: Optional[str] = Query(None, description="8-10, 11-13 or 14-17"),
          current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
          lang: str = Depends(get_lang)):
    """Conversation coach: how to talk with your child about this alert, for their age.
    Templates only (no external AI); built from the categories, never from the message."""
    _, a = _family_alert(db, current_user, alert_id)
    return {"alert_id": a.id, **build_coach(_cats(a), a.severity or 2, bool(a.repeated), age_band,
                                            a.source_app, lang)}


@router.put("/{alert_id}/read", status_code=200)
def mark_read(alert_id: str, current_user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    _, alert = _family_alert(db, current_user, alert_id)
    alert.is_read = True
    if _status(alert) == "new":
        alert.status = "seen"
        alert.status_changed_at = utcnow()
    db.commit()
    return {"status": "marked_read"}


@router.put("/{alert_id}/status", status_code=200)
def set_status(alert_id: str, body: AlertStatusUpdate, current_user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """new / seen / resolved / false_positive.

    resolved and false_positive store a feedback row for retraining: categories, scores
    and severity only. The message text is copied ONLY when share_text is true (the
    guardian ticked "share this message to improve detection")."""
    family, alert = _family_alert(db, current_user, alert_id)
    status = "seen" if body.status == "open" else body.status     # "open" = the app's "reopen"
    alert.status = status
    alert.status_changed_at = utcnow()
    alert.is_read = status != "new"
    if body.note is not None:
        alert.guardian_note = body.note.strip()[:200] or None

    existing = db.query(ModelFeedback).filter(ModelFeedback.alert_id == alert.id).first()
    recorded = False
    if status in ("resolved", "false_positive") and not alert.is_test:
        fb = existing or ModelFeedback(family_id=family.id, child_id=alert.child_id, alert_id=alert.id)
        fb.verdict = "false_positive" if status == "false_positive" else "confirmed"
        fb.categories, fb.scores, fb.severity = alert.categories, alert.scores, alert.severity
        fb.prob_bully, fb.source_app = alert.prob_bully, alert.source_app
        fb.model_source = classifier.model_source(public=True)
        fb.text = alert.message_text if body.share_text else None
        if existing is None:
            db.add(fb)
        recorded = True
    elif existing is not None:      # moved back to new/seen: the verdict is withdrawn
        db.delete(existing)

    audit(db, family.id, current_user, "alert.status", alert.id,
          f"status={status}" + (" shared_text" if recorded and body.share_text else ""))
    db.commit()
    return {"status": status, "feedback_recorded": recorded,
            "text_shared": bool(recorded and body.share_text)}


@router.delete("/{alert_id}", status_code=200)
def delete_alert(alert_id: str, current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Guardians can delete an alert (and the stored message) at any time. If they had
    shared the text for retraining, that copy is deleted too; only the labels stay."""
    family, alert = _family_alert(db, current_user, alert_id)
    db.query(ModelFeedback).filter(ModelFeedback.alert_id == alert.id).update(
        {"alert_id": None, "text": None}, synchronize_session=False)
    db.delete(alert)
    audit(db, family.id, current_user, "alert.delete", alert_id)
    db.commit()
    return {"status": "deleted"}


@router.get("/{alert_id}", response_model=AlertResponse)
def get_alert(alert_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """One alert of the guardian's family (the app opens it straight from a tapped push).
    Defined last so /digest and /senders keep their own routes."""
    family, a = _family_alert(db, current_user, alert_id)
    names = children_names(db, family)
    if a.child_id not in names:     # a child who was removed from the family: keep the name
        u = db.query(User).filter(User.id == a.child_id).first()
        if u:
            names[a.child_id] = u.first_name
    return _to_response(a, names)
