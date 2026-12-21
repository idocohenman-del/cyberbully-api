"""Deletes data when its time is up. Runs at startup, on GET /alerts and hourly
from the background job in main.py.

  alerts          ALERT_RETENTION_DAYS (30), or less if the family chose fewer days
  check-ins       same as the family's alerts
  audit log       AUDIT_RETENTION_DAYS (180); holds no message text
  model feedback  FEEDBACK_RETENTION_DAYS (180); text only where the guardian opted in
  refresh tokens  removed 7 days after they expire or are revoked
  device tokens   removed 7 days after they are revoked (Round 3)
"""
import logging
import os
from datetime import timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from .access import RETENTION_DAYS, family_settings
from .models import Alert, AuditLog, CheckIn, DeviceToken, Family, ModelFeedback, RefreshToken
from .timeutil import utcnow

log = logging.getLogger(__name__)

AUDIT_RETENTION_DAYS = int(os.getenv("AUDIT_RETENTION_DAYS", "180"))
FEEDBACK_RETENTION_DAYS = int(os.getenv("FEEDBACK_RETENTION_DAYS", "180"))


def purge_expired(db: Session) -> dict:
    now = utcnow()
    n = {"alerts": 0, "checkins": 0, "audit": 0, "feedback": 0, "refresh_tokens": 0, "device_tokens": 0}

    cutoff = now - timedelta(days=RETENTION_DAYS)
    n["alerts"] += db.query(Alert).filter(Alert.timestamp < cutoff).delete(synchronize_session=False)
    n["checkins"] += db.query(CheckIn).filter(CheckIn.created_at < cutoff).delete(synchronize_session=False)

    # Families that chose a shorter retention.
    for fam in db.query(Family).filter(Family.settings.isnot(None)).all():
        days = family_settings(fam)["retention_days"]
        if days < RETENTION_DAYS:
            fc = now - timedelta(days=days)
            n["alerts"] += (db.query(Alert).filter(Alert.family_id == fam.id, Alert.timestamp < fc)
                            .delete(synchronize_session=False))
            n["checkins"] += (db.query(CheckIn).filter(CheckIn.family_id == fam.id, CheckIn.created_at < fc)
                              .delete(synchronize_session=False))

    n["audit"] = (db.query(AuditLog).filter(AuditLog.created_at < now - timedelta(days=AUDIT_RETENTION_DAYS))
                  .delete(synchronize_session=False))
    n["feedback"] = (db.query(ModelFeedback)
                     .filter(ModelFeedback.created_at < now - timedelta(days=FEEDBACK_RETENTION_DAYS))
                     .delete(synchronize_session=False))
    week_ago = now - timedelta(days=7)
    n["refresh_tokens"] = (db.query(RefreshToken)
                           .filter(or_(RefreshToken.expires_at < week_ago, RefreshToken.revoked_at < week_ago))
                           .delete(synchronize_session=False))
    n["device_tokens"] = (db.query(DeviceToken).filter(DeviceToken.revoked_at < week_ago)
                          .delete(synchronize_session=False))
    if any(n.values()):
        db.commit()
        log.info("retention: deleted %s", {k: v for k, v in n.items() if v})
    return n
