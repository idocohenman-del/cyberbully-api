"""Weekly wellbeing report (v3): counts, categories and trends per child. No message
text and no sender names leave this endpoint, only numbers and plain-language lines."""
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..access import child_in_family, children_names, family_settings, require_family
from ..database import get_db
from ..dependencies import get_current_user
from ..i18n import get_lang
from ..models import Alert, CheckIn, User, real_alerts
from ..insights import risk_insights
from ..reports import wellbeing_report
from ..timeutil import as_utc, utcnow

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/wellbeing")
def wellbeing(days: int = Query(7, ge=1, le=30), child_id: Optional[str] = None,
              current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
              lang: str = Depends(get_lang)):
    """The last `days` days compared with the `days` before (capped by retention)."""
    family = require_family(db, current_user)
    names = children_names(db, family)
    ids = None
    if child_id:
        child_in_family(db, family, child_id)
        ids = [child_id]
    end = utcnow()
    start = end - timedelta(days=days)
    since = start - timedelta(days=days)
    alerts = [{"child_id": a.child_id, "categories": [c for c in (a.categories or "bullying").split(",") if c],
               "severity": a.severity or 2, "timestamp": as_utc(a.timestamp), "source_app": a.source_app,
               "sender_key": a.sender_key, "status": a.status or ("seen" if a.is_read else "new")}
              for a in db.query(Alert).filter(Alert.family_id == family.id, Alert.timestamp >= since,
                                                     real_alerts()).all()]
    checkins = [{"child_id": c.child_id, "initiator": c.initiator, "response": c.response,
                 "created_at": as_utc(c.created_at)}
                for c in db.query(CheckIn).filter(CheckIn.family_id == family.id, CheckIn.created_at >= start).all()]
    s = family_settings(family)
    out = wellbeing_report(alerts, checkins, names, start, end, days, s.get("timezone"),
                           s.get("utc_offset_minutes", 0), child_ids=ids, lang=lang)
    out["retention_days"] = s["retention_days"]
    out["comparison_complete"] = 2 * days <= s["retention_days"]
    return out


@router.get("/insights")
def insights(days: int = Query(30, ge=7, le=90), child_id: Optional[str] = None,
             current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
             lang: str = Depends(get_lang)):
    """Per-app and time-of-day risk patterns ("most alerts come from Instagram after 22:00").
    Counts only: no message text, no sender names. False alarms are left out. The window
    is capped by the family's retention (older alerts no longer exist)."""
    family = require_family(db, current_user)
    if child_id:
        child_in_family(db, family, child_id)
    s = family_settings(family)
    days = max(7, min(days, s["retention_days"]))
    since = utcnow() - timedelta(days=days)
    q = db.query(Alert).filter(Alert.family_id == family.id, Alert.timestamp >= since, real_alerts())
    if child_id:
        q = q.filter(Alert.child_id == child_id)
    rows = [{"timestamp": as_utc(a.timestamp), "source_app": a.source_app,
             "categories": [c for c in (a.categories or "bullying").split(",") if c],
             "severity": a.severity or 2, "status": a.status or ("seen" if a.is_read else "new")}
            for a in q.all()]
    out = risk_insights(rows, s, days, lang=lang)
    out["child_id"] = child_id
    out["school_hours"] = s["school_hours"]
    return out
