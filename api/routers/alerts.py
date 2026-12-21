"""
Alerts.

The child's phone sends every message notification to POST /alerts/monitor.
The SERVER classifies it, decides whether it is bullying, and only then stores
an alert and notifies the guardian. Nothing the phone says about the result is
trusted. Safe messages are never stored.
"""
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import classifier
from ..database import get_db
from ..dependencies import get_current_user
from ..fcm import send_push
from ..models import Alert, Family, FamilyMember, User
from ..schemas import AlertCreateRequest, AlertResponse, MonitorRequest
from ..security import rate_limit

log = logging.getLogger(__name__)
router = APIRouter(prefix="/alerts", tags=["alerts"])

RETENTION_DAYS = int(os.getenv("ALERT_RETENTION_DAYS", "30"))
MAX_STORED_CHARS = 280
PUSH_COOLDOWN = timedelta(minutes=5)
REPEAT_WINDOW = timedelta(hours=24)
REPEAT_COUNT = 3          # this many flagged messages from one sender in 24h → escalate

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
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    n = db.query(Alert).filter(Alert.timestamp < cutoff).delete()
    if n:
        db.commit()
        log.info("retention: deleted %d alerts older than %d days", n, RETENTION_DAYS)
    return n


def process_message(db: Session, child: User, text: str, source_app: str | None,
                    sender: str | None) -> dict:
    """Classify one message and, if it is harmful, store + notify. Returns the verdict."""
    member = db.query(FamilyMember).filter(FamilyMember.child_id == child.id).first()
    if not member:
        raise HTTPException(400, "child is not linked to any family - use POST /family/join first")

    try:
        result = classifier.classify(text)
    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc))

    flagged = result["flagged"]
    if not flagged:
        return {"flagged": False, "severity": result["severity"]}

    severity = result["severity"]
    key = _sender_key(sender)
    repeated = False
    if key:
        since = datetime.now(timezone.utc) - REPEAT_WINDOW
        recent = (db.query(Alert)
                  .filter(Alert.child_id == child.id, Alert.sender_key == key, Alert.timestamp >= since)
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
    )
    db.add(alert)

    # High severity always pushes. Otherwise at most one push per child+app per 5 minutes.
    now = datetime.now(timezone.utc)
    recent_push = (db.query(Alert)
                   .filter(Alert.child_id == child.id, Alert.source_app == source_app,
                           Alert.pushed == True, Alert.timestamp >= now - PUSH_COOLDOWN)  # noqa: E712
                   .first())
    if severity >= 3 or not recent_push:
        family = db.query(Family).filter(Family.id == member.family_id).first()
        guardian = family and db.query(User).filter(User.id == family.guardian_id).first()
        if guardian and guardian.fcm_token:
            what = " and ".join(LABELS.get(c, c) for c in flagged[:2])
            urgent = "URGENT: " if severity >= 3 else ""
            again = " (repeatedly)" if repeated else ""
            send_push(guardian.fcm_token, f"{urgent}Cyberbullying alert",
                      f"{child.first_name or 'Your child'} received {what}{again} on {source_app or 'an app'}")
            alert.pushed = True

    db.commit()
    log.info("alert stored: child=%s severity=%s categories=%s", child.id, severity, alert.categories)
    return {"flagged": True, "severity": severity, "categories": flagged, "repeated": repeated,
            "alert_id": alert.id}


@router.post("/monitor", dependencies=[Depends(rate_limit("monitor", 120, 60))])
def monitor(body: MonitorRequest, current_user: User = Depends(get_current_user),
            db: Session = Depends(get_db)):
    if current_user.role != "child":
        raise HTTPException(403, "only child apps can send messages")
    return process_message(db, current_user, body.text, body.source_app, body.sender)


@router.post("", status_code=201, dependencies=[Depends(rate_limit("monitor", 120, 60))])
def create_alert(body: AlertCreateRequest, current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Kept for old app versions. Whatever they claim, the server re-classifies."""
    if current_user.role != "child":
        raise HTTPException(403, "only child apps can send alerts")
    verdict = process_message(db, current_user, body.message_text, body.source_app, None)
    return {"alert_id": verdict.get("alert_id"), "status": "created" if verdict["flagged"] else "ignored"}


def _guardian_family(db: Session, user: User) -> Family | None:
    if user.role != "guardian":
        raise HTTPException(403, "guardians only")
    return db.query(Family).filter(Family.guardian_id == user.id).first()


@router.get("", response_model=List[AlertResponse])
def get_alerts(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    family = _guardian_family(db, current_user)
    if not family:
        return []
    purge_old_alerts(db)
    alerts = (db.query(Alert)
              .filter(Alert.family_id == family.id, Alert.is_bullying == True)  # noqa: E712
              .order_by(Alert.timestamp.desc()).limit(500).all())
    ids = list({a.child_id for a in alerts})
    names = {u.id: u.first_name for u in db.query(User).filter(User.id.in_(ids)).all()} if ids else {}
    # Built field by field: `categories` is stored as "a,b", and rows created before
    # v2 have NULL severity/repeated, which model_validate() would reject.
    return [
        AlertResponse(
            id=a.id, child_id=a.child_id, child_first_name=names.get(a.child_id) or "Child",
            message_text=a.message_text, source_app=a.source_app, prob_bully=a.prob_bully,
            is_bullying=bool(a.is_bullying),
            categories=[c for c in (a.categories or "bullying").split(",") if c],
            severity=a.severity or 2, sender=a.sender, repeated=bool(a.repeated),
            timestamp=a.timestamp, is_read=bool(a.is_read),
        )
        for a in alerts
    ]


@router.put("/{alert_id}/read", status_code=200)
def mark_read(alert_id: str, current_user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    family = _guardian_family(db, current_user)
    alert = family and db.query(Alert).filter(Alert.id == alert_id, Alert.family_id == family.id).first()
    if not alert:
        raise HTTPException(404, "alert not found")
    alert.is_read = True
    db.commit()
    return {"status": "marked_read"}


@router.delete("/{alert_id}", status_code=200)
def delete_alert(alert_id: str, current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Guardians can delete an alert (and the stored message) at any time."""
    family = _guardian_family(db, current_user)
    n = family and db.query(Alert).filter(Alert.id == alert_id, Alert.family_id == family.id).delete()
    if not n:
        raise HTTPException(404, "alert not found")
    db.commit()
    return {"status": "deleted"}
