"""Check-ins (v3): a guardian sends a gentle "how are you?", the child answers with one
tap, and the child can press "I'm OK" / "I need help" at any time.

Push notifications go through Google FCM, so they never carry the guardian's text or
the child's note: only "X sent you a check-in" / "X needs help". The app fetches the
text from this server. "I need help" always pushes at once, even in quiet hours.
"""
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from ..errors import ApiError
from sqlalchemy.orm import Session

from ..access import (audit, child_in_family, child_membership, children_names, family_settings,
                      guardians_of, require_family)
from ..database import get_db
from ..dependencies import child_device_auth, get_current_user
from ..fcm import send_push
from ..i18n import get_lang, localized, t, user_lang
from ..models import CheckIn, Family, User
from ..policy import in_quiet_hours
from ..schemas import CheckInCreate, CheckInReply, HelpSignal
from ..security import rate_limit
from ..timeutil import iso, utcnow

router = APIRouter(prefix="/checkins", tags=["checkins"])

MAX_CHECKINS_PER_DAY = 5      # per child: a check-in should feel like care, not surveillance
PENDING_WINDOW = timedelta(days=7)

TEMPLATES = [
    {"id": "thinking_of_you", "text": "Just thinking of you. How is your day going?"},
    {"id": "here_for_you",    "text": "Hey, I'm here if you ever want to talk about anything."},
    {"id": "friends",         "text": "How are things with your friends lately?"},
    {"id": "together",        "text": "Want to spend some time together later? Your pick."},
    {"id": "proud",           "text": "Just wanted to say I'm proud of you."},
]
_TEMPLATE_TEXT = {t["id"]: t["text"] for t in TEMPLATES}


def _out(c: CheckIn, names: dict = None) -> dict:
    return {"id": c.id, "child_id": c.child_id, "child_first_name": (names or {}).get(c.child_id),
            "initiator": c.initiator, "guardian_id": c.guardian_id, "message": c.message,
            "response": c.response, "note": c.note, "created_at": iso(c.created_at),
            "responded_at": iso(c.responded_at), "acknowledged": c.acknowledged_at is not None,
            "acknowledged_at": iso(c.acknowledged_at)}


def _notify_guardians(db: Session, family: Family, title, body: str = None, urgent: bool = False,
                      data: dict = None) -> int:
    """`title` is a str (with `body`) or a callable lang -> (title, body): each guardian
    gets the push in their own stored language. `data` = ids only (what the app opens)."""
    if not urgent and in_quiet_hours(utcnow(), family_settings(family)):
        return 0
    render, texts = localized(title, body), {}
    sent, seen = 0, set()
    for g in guardians_of(db, family):
        if g.fcm_token and g.fcm_token not in seen:
            seen.add(g.fcm_token)
            lang = user_lang(g)
            if lang not in texts:
                texts[lang] = render(lang)
            if data:
                r = send_push(g.fcm_token, *texts[lang], data=data)
            else:
                r = send_push(g.fcm_token, *texts[lang])
            if r == "unregistered":         # dead token: forget it; "notified 0" tells the child to call
                g.fcm_token = None
                continue
            sent += 1
    return sent


# ── guardian side ─────────────────────────────────────────────────────────────

@router.get("/templates")
def templates(current_user: User = Depends(get_current_user), lang: str = Depends(get_lang)):
    if current_user.role != "guardian":
        raise ApiError(403, "guardians only", "guardian_only")
    return [{"id": x["id"], "text": t(lang, x["text"])} for x in TEMPLATES]


@router.post("", status_code=201, dependencies=[Depends(rate_limit("checkin_send", 20, 3600))])
def send_checkin(body: CheckInCreate, current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db), lang: str = Depends(get_lang)):
    family = require_family(db, current_user)
    child = child_in_family(db, family, body.child_id)
    if not family_settings(family)["checkins_enabled"]:
        raise ApiError(409, "check-ins are switched off in the family settings", "checkins_disabled")
    # a template is stored in the sending guardian's language (the child reads that text)
    text = (body.message or "").strip() or t(lang, _TEMPLATE_TEXT.get(body.template_id or "", ""))
    if not text:
        raise HTTPException(422, "send a message or a template_id from GET /checkins/templates")
    since = utcnow() - timedelta(days=1)
    sent_today = (db.query(CheckIn).filter(CheckIn.child_id == child.id, CheckIn.initiator == "guardian",
                                           CheckIn.created_at >= since).count())
    if sent_today >= MAX_CHECKINS_PER_DAY:
        raise ApiError(429, f"at most {MAX_CHECKINS_PER_DAY} check-ins per child per day", "checkin_daily_limit")

    c = CheckIn(family_id=family.id, child_id=child.id, initiator="guardian",
                guardian_id=current_user.id, message=text[:200])
    db.add(c)
    db.flush()
    audit(db, family.id, current_user, "checkin.send", c.id)
    pushed = False
    if child.fcm_token:
        c_lang = user_lang(child)          # the child's phone language
        r = send_push(child.fcm_token,
                      t(c_lang, "{name} checked in", name=current_user.first_name or t(c_lang, "Your guardian")),
                      t(c_lang, "Tap to reply"),
                      data={"type": "checkin", "checkin_id": c.id})      # the child app opens the reply
        pushed = r != "unregistered"
        if not pushed:
            child.fcm_token = None
    db.commit()
    return _out(c) | {"pushed": pushed}


@router.get("")
def list_checkins(child_id: Optional[str] = None, days: int = Query(30, ge=1, le=90),
                  limit: int = Query(100, ge=1, le=500),
                  current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Check-ins sent and the child's own OK / help signals, newest first."""
    family = require_family(db, current_user)
    q = db.query(CheckIn).filter(CheckIn.family_id == family.id,
                                 CheckIn.created_at >= utcnow() - timedelta(days=days))
    if child_id:
        q = q.filter(CheckIn.child_id == child_id)
    names = children_names(db, family)
    return [_out(c, names) for c in q.order_by(CheckIn.created_at.desc()).limit(limit).all()]


@router.put("/{checkin_id}/ack")
def acknowledge(checkin_id: str, current_user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    """'I saw it': the child's app shows that a guardian saw their signal."""
    family = require_family(db, current_user)
    c = db.query(CheckIn).filter(CheckIn.id == checkin_id, CheckIn.family_id == family.id).first()
    if not c:
        raise ApiError(404, "check-in not found", "not_found")
    if c.acknowledged_at is None:
        c.acknowledged_at, c.acknowledged_by = utcnow(), current_user.id
        audit(db, family.id, current_user, "checkin.ack", c.id)
        db.commit()
    return _out(c)


# ── child side ────────────────────────────────────────────────────────────────

@router.get("/pending")
def pending(current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
            lang: str = Depends(get_lang)):
    """Check-ins from a guardian this child has not answered yet (last 7 days)."""
    m = child_membership(db, current_user)
    rows = (db.query(CheckIn)          # a former family's check-ins stay with that family
            .filter(CheckIn.child_id == current_user.id, CheckIn.family_id == m.family_id,
                    CheckIn.initiator == "guardian",
                    CheckIn.response.is_(None), CheckIn.created_at >= utcnow() - PENDING_WINDOW)
            .order_by(CheckIn.created_at.desc()).all())
    gids = list({c.guardian_id for c in rows if c.guardian_id})
    gnames = {u.id: u.first_name for u in db.query(User).filter(User.id.in_(gids)).all()} if gids else {}
    return [{"id": c.id, "from": gnames.get(c.guardian_id) or t(lang, "Your guardian"), "message": c.message,
             "created_at": iso(c.created_at)} for c in rows]


@router.get("/mine")
def my_signals(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The child's own recent signals and answers, with whether a guardian saw them."""
    m = child_membership(db, current_user)
    rows = (db.query(CheckIn)
            .filter(CheckIn.child_id == current_user.id, CheckIn.family_id == m.family_id,
                    CheckIn.response.isnot(None),
                    CheckIn.created_at >= utcnow() - PENDING_WINDOW)
            .order_by(CheckIn.created_at.desc()).limit(20).all())
    return [{"id": c.id, "initiator": c.initiator, "response": c.response,
             "created_at": iso(c.created_at), "acknowledged": c.acknowledged_at is not None}
            for c in rows]


def _child_family(db: Session, child: User) -> Family:
    m = child_membership(db, child)
    return db.query(Family).filter(Family.id == m.family_id).first()


@router.post("/{checkin_id}/reply", dependencies=[Depends(rate_limit("checkin_reply", 30, 600))])
def reply(checkin_id: str, body: CheckInReply, current_user: User = Depends(get_current_user),
          db: Session = Depends(get_db)):
    family = _child_family(db, current_user)
    c = db.query(CheckIn).filter(CheckIn.id == checkin_id, CheckIn.child_id == current_user.id,
                                 CheckIn.family_id == family.id,      # not a former family's
                                 CheckIn.initiator == "guardian").first()
    if not c:
        raise ApiError(404, "check-in not found", "not_found")
    if c.response:
        raise ApiError(409, "already answered", "already_answered")
    c.response, c.note, c.responded_at = body.response, (body.note or "").strip()[:140] or None, utcnow()
    first, response = current_user.first_name, body.response
    titles = {"ok": "{name} is OK", "talk": "{name} would like to talk", "help": "URGENT: {name} needs help"}
    sent = _notify_guardians(
        db, family,
        lambda lang: (t(lang, titles[response], name=first or t(lang, "Your child")),
                      t(lang, "Open the app to see the reply")),
        urgent=response == "help",
        data={"type": "checkin_reply", "checkin_id": c.id, "child_id": current_user.id})
    db.commit()
    return {"status": "sent", "notified_guardians": sent}


def record_signal(db: Session, child: User, kind: str, note: Optional[str]) -> dict:
    """The child's own "I'm OK" / "I need help". Shared with POST /alerts/help."""
    family = _child_family(db, child)
    c = CheckIn(family_id=family.id, child_id=child.id, initiator="child",
                response=kind, note=(note or "").strip()[:140] or None, responded_at=utcnow())
    db.add(c)
    db.flush()
    sent = 0
    if kind == "help":
        first = child.first_name
        sent = _notify_guardians(
            db, family,
            lambda lang: (t(lang, "URGENT: {name} needs help", name=first or t(lang, "Your child")),
                          t(lang, 'They pressed "I need help". Open the app.')),
            urgent=True, data={"type": "help", "checkin_id": c.id, "child_id": child.id})
    db.commit()
    return {"id": c.id, "status": "sent", "notified_guardians": sent}


@router.post("/help", status_code=201, dependencies=[Depends(rate_limit("help", 10, 600))])
def help_signal(body: HelpSignal, current_user: User = Depends(child_device_auth("help")),
                db: Session = Depends(get_db)):
    """The child's own button. 'help' pushes every guardian at once, whatever the settings.
    Works with the phone's device token too, so it never fails because a sign-in ran out."""
    return record_signal(db, current_user, body.kind, body.note)
