"""Weekly wellbeing report (v3): counts, categories and trends per child. No message
text and no sender names leave this endpoint, only numbers and plain-language lines."""
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..access import child_in_family, children_names, family_settings, require_family
from ..database import get_db
from ..dependencies import get_current_user
from ..models import Alert, CheckIn, User
from ..reports import wellbeing_report
from ..timeutil import as_utc, utcnow

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/wellbeing")
def wellbeing(days: int = Query(7, ge=1, le=30), child_id: Optional[str] = None,
              current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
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
              for a in db.query(Alert).filter(Alert.family_id == family.id, Alert.timestamp >= since).all()]
    checkins = [{"child_id": c.child_id, "initiator": c.initiator, "response": c.response,
                 "created_at": as_utc(c.created_at)}
                for c in db.query(CheckIn).filter(CheckIn.family_id == family.id, CheckIn.created_at >= start).all()]
    s = family_settings(family)
    out = wellbeing_report(alerts, checkins, names, start, end, days, s.get("timezone"),
                           s.get("utc_offset_minutes", 0), child_ids=ids)
    out["retention_days"] = s["retention_days"]
    out["comparison_complete"] = 2 * days <= s["retention_days"]
    return out
