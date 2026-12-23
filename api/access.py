"""Who belongs to which family. Every family-scoped route goes through here, so a
co-guardian sees exactly what the owner sees and nobody sees another family."""
import json
import logging
import os

from .errors import ApiError
from sqlalchemy.orm import Session

from .models import AuditLog, Family, FamilyGuardian, FamilyMember, User
from .policy import SettingsError, default_settings, normalize_settings

log = logging.getLogger(__name__)

RETENTION_DAYS = int(os.getenv("ALERT_RETENTION_DAYS", "30"))


def family_of_guardian(db: Session, user: User):
    """The family this guardian owns or co-guards, or None. 403 for non-guardians."""
    if user.role != "guardian":
        raise ApiError(403, "guardians only", "guardian_only")
    fam = db.query(Family).filter(Family.guardian_id == user.id).first()
    if fam:
        return fam
    link = db.query(FamilyGuardian).filter(FamilyGuardian.guardian_id == user.id).first()
    return link and db.query(Family).filter(Family.id == link.family_id).first()


def require_family(db: Session, user: User, missing_status: int = 404) -> Family:
    fam = family_of_guardian(db, user)
    if not fam:
        raise ApiError(missing_status, "no family created yet", "no_family")
    return fam


def is_owner(family: Family, user: User) -> bool:
    return family.guardian_id == user.id


def guardians_of(db: Session, family: Family) -> list:
    """Owner first, then co-guardians in the order they joined."""
    ids = [family.guardian_id] + [
        g.guardian_id for g in db.query(FamilyGuardian)
        .filter(FamilyGuardian.family_id == family.id)
        .order_by(FamilyGuardian.added_at).all()]
    users = {u.id: u for u in db.query(User).filter(User.id.in_(ids)).all()} if ids else {}
    return [users[i] for i in ids if i in users]


def child_membership(db: Session, user: User, required: bool = True):
    if user.role != "child":
        raise ApiError(403, "children only", "child_only")
    m = db.query(FamilyMember).filter(FamilyMember.child_id == user.id).first()
    if not m and required:
        raise ApiError(400, "child is not linked to any family - use POST /family/join first", "not_linked")
    return m


def child_in_family(db: Session, family: Family, child_id: str) -> User:
    m = db.query(FamilyMember).filter(FamilyMember.family_id == family.id,
                                      FamilyMember.child_id == child_id).first()
    child = m and db.query(User).filter(User.id == child_id).first()
    if not child:
        raise ApiError(404, "child not found in your family", "child_not_in_family")
    return child


def children_names(db: Session, family: Family) -> dict:
    ids = [m.child_id for m in db.query(FamilyMember).filter(FamilyMember.family_id == family.id).all()]
    if not ids:
        return {}
    return {u.id: (u.first_name or "Child") for u in db.query(User).filter(User.id.in_(ids)).all()}


# ── settings ──────────────────────────────────────────────────────────────────

def family_settings(family) -> dict:
    """Stored settings, validated and merged over the defaults. Bad JSON -> defaults."""
    if family is None or not family.settings:
        return default_settings(RETENTION_DAYS)
    try:
        stored = json.loads(family.settings)
        return normalize_settings({}, RETENTION_DAYS, base=stored if isinstance(stored, dict) else None)
    except (ValueError, SettingsError) as exc:
        log.warning("family %s has unreadable settings (%s); using defaults", family.id, exc)
        return default_settings(RETENTION_DAYS)


def save_settings(family: Family, settings: dict) -> None:
    family.settings = json.dumps(settings, separators=(",", ":"))


# ── audit log ─────────────────────────────────────────────────────────────────

def audit(db: Session, family_id: str, actor: User, action: str, target_id: str = None,
          detail: str = None) -> None:
    """Add (not commit) one audit row. Never pass message text in `detail`."""
    db.add(AuditLog(family_id=family_id, actor_id=actor.id if actor else None, action=action,
                    target_id=target_id, detail=(detail or None) and detail[:200]))
