"""Family settings, co-guardians, invite rotation and the audit log (v3)."""
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from ..errors import ApiError
from sqlalchemy.orm import Session

from ..access import (RETENTION_DAYS, audit, child_membership, family_of_guardian, family_settings,
                      guardians_of, is_owner, require_family, save_settings)
from ..crypto_util import hash_token, new_code
from ..database import get_db
from ..dependencies import child_device_auth, get_current_user
from ..i18n import get_lang, t
from ..models import Alert, AuditLog, Family, FamilyGuardian, FamilyMember, RegisteredChild, User
from ..policy import (KNOWN_CATEGORIES, NEVER_OFF, PUSH_MODES, SENSITIVITY_LEVELS, SettingsError,
                      normalize_settings)
from ..schemas import GuardianJoinRequest
from ..security import rate_limit
from ..timeutil import as_utc, iso, utcnow

router = APIRouter(prefix="/family", tags=["family"])

GUARDIAN_INVITE_TTL = timedelta(hours=48)


# ── settings ──────────────────────────────────────────────────────────────────

def _limits() -> dict:
    return {"max_retention_days": RETENTION_DAYS, "categories": list(KNOWN_CATEGORIES),
            "sensitivity_levels": list(SENSITIVITY_LEVELS), "push_modes": list(PUSH_MODES),
            "cannot_be_off": list(NEVER_OFF),
            # Round 3
            "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],   # school_hours.days: 0 = Mon
            "app_names": ["WhatsApp", "WhatsApp Business", "Instagram", "Threads", "TikTok", "Snapchat",
                          "Telegram", "Discord", "Messenger", "Facebook", "Messages", "Samsung Messages",
                          "X", "Reddit", "Roblox"]}


@router.get("/settings")
def get_settings(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    family = require_family(db, current_user)
    return {"settings": family_settings(family), "limits": _limits()}


@router.put("/settings")
def update_settings(body: dict = Body(...), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Partial update: send only what changes. Returns the full settings."""
    family = require_family(db, current_user)
    current = family_settings(family)
    try:
        new = normalize_settings(body, RETENTION_DAYS, base=current)
    except SettingsError as exc:
        raise ApiError(422, str(exc), "invalid_settings")
    changed = sorted(k for k in new if new[k] != current.get(k))
    save_settings(family, new)
    if changed:
        audit(db, family.id, current_user, "settings.update", family.id, "changed=" + ",".join(changed))
    db.commit()
    return {"settings": new, "limits": _limits()}


@router.get("/child-config")
def child_config(current_user: User = Depends(child_device_auth("config")), db: Session = Depends(get_db)):
    """For the child's phone: which apps to forward (empty = all supported apps). Filtering
    on the phone saves battery and means switched-off apps never leave the device."""
    member = child_membership(db, current_user)
    family = db.query(Family).filter(Family.id == member.family_id).first()
    s = family_settings(family)
    return {"monitored_apps": s["monitored_apps"], "checkins_enabled": s["checkins_enabled"],
            "help_button": True, "server_time": utcnow().isoformat()}


# ── invite code for children ─────────────────────────────────────────────────

@router.post("/invite/rotate")
def rotate_invite(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """New child invite code; the old one stops working. Children already joined stay."""
    from .family import _gen_code
    family = require_family(db, current_user)
    for _ in range(10):
        code = _gen_code()
        if not db.query(Family).filter(Family.invite_code == code).first():
            break
    family.invite_code = code
    audit(db, family.id, current_user, "invite.rotate", family.id)
    db.commit()
    return {"family_id": family.id, "invite_code": code}


# ── co-guardians ─────────────────────────────────────────────────────────────

@router.get("/guardians")
def list_guardians(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    family = require_family(db, current_user)
    pending = bool(family.guardian_invite_hash and family.guardian_invite_expires
                   and as_utc(family.guardian_invite_expires) > utcnow())
    return {
        "family_id": family.id,
        "guardians": [{"id": g.id, "first_name": g.first_name or "", "last_name": g.last_name or "",
                       "email": g.email, "is_owner": g.id == family.guardian_id,
                       "is_me": g.id == current_user.id}
                      for g in guardians_of(db, family)],
        "invite_pending": pending,
        "invite_expires_at": iso(family.guardian_invite_expires) if pending else None,
    }


@router.post("/guardians/invite", dependencies=[Depends(rate_limit("guardian_invite", 10, 3600))])
def invite_guardian(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Owner only. A one-time code for a second guardian, valid 48 hours. Only its hash is
    stored, so show it now: it cannot be read back later (make a new one instead)."""
    family = require_family(db, current_user)
    if not is_owner(family, current_user):
        raise ApiError(403, "only the guardian who created the family can invite another guardian", "owner_only")
    code = new_code(10)
    family.guardian_invite_hash = hash_token(code)
    family.guardian_invite_expires = utcnow() + GUARDIAN_INVITE_TTL
    audit(db, family.id, current_user, "guardian.invite", family.id)
    db.commit()
    return {"code": code, "expires_at": iso(family.guardian_invite_expires)}


def _is_empty_family(db: Session, family: Family) -> bool:
    return not (db.query(FamilyMember).filter(FamilyMember.family_id == family.id).first()
                or db.query(RegisteredChild).filter(RegisteredChild.family_id == family.id).first()
                or db.query(Alert).filter(Alert.family_id == family.id).first())


@router.post("/guardians/join", dependencies=[Depends(rate_limit("guardian_join", 10, 600))])
def join_as_guardian(body: GuardianJoinRequest, current_user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    if current_user.role != "guardian":
        raise ApiError(403, "only guardian accounts can join as a guardian", "guardian_only")
    family = (db.query(Family)
              .filter(Family.guardian_invite_hash == hash_token(body.code.strip().upper())).first())
    if not family or not family.guardian_invite_expires or as_utc(family.guardian_invite_expires) <= utcnow():
        raise ApiError(404, "invite code not found or expired", "invite_not_found")
    if family.guardian_id == current_user.id:
        raise ApiError(400, "you already own this family", "already_owner")

    mine = family_of_guardian(db, current_user)
    if mine and mine.id == family.id:
        return {"status": "already_joined", "family_id": family.id}
    if mine:
        # The app creates a family on first open, so a new guardian usually owns an empty one.
        if not is_owner(mine, current_user) or not _is_empty_family(db, mine) \
                or db.query(FamilyGuardian).filter(FamilyGuardian.family_id == mine.id).first():
            raise ApiError(409, "You already belong to another family. Leave it or delete it first.", "already_in_family")
        db.query(AuditLog).filter(AuditLog.family_id == mine.id).delete(synchronize_session=False)
        db.delete(mine)
        db.flush()

    db.add(FamilyGuardian(family_id=family.id, guardian_id=current_user.id))
    family.guardian_invite_hash = None          # single use
    family.guardian_invite_expires = None
    audit(db, family.id, current_user, "guardian.join", current_user.id)
    db.commit()
    return {"status": "joined", "family_id": family.id, "invite_code": family.invite_code}


@router.delete("/guardians/{guardian_id}")
def remove_guardian(guardian_id: str, current_user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """The owner removes a co-guardian, or a co-guardian leaves (their own id)."""
    family = require_family(db, current_user)
    if guardian_id == family.guardian_id:
        raise HTTPException(400, "the family owner cannot be removed (delete the account instead)")
    if not is_owner(family, current_user) and guardian_id != current_user.id:
        raise ApiError(403, "only the owner can remove another guardian", "owner_only")
    link = db.query(FamilyGuardian).filter(FamilyGuardian.family_id == family.id,
                                           FamilyGuardian.guardian_id == guardian_id).first()
    if not link:
        raise ApiError(404, "guardian not found in your family", "not_found")
    db.delete(link)
    audit(db, family.id, current_user, "guardian.remove" if guardian_id != current_user.id
          else "guardian.leave", guardian_id)
    db.commit()
    return {"status": "removed"}


# ── audit log ─────────────────────────────────────────────────────────────────

@router.get("/audit")
def get_audit(limit: int = Query(100, ge=1, le=500), before: Optional[str] = None,
              current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
              lang: str = Depends(get_lang)):
    """What the family's guardians did, newest first. Holds no message text."""
    family = require_family(db, current_user)
    q = db.query(AuditLog).filter(AuditLog.family_id == family.id)
    if before:
        from ..timeutil import parse_iso
        try:
            q = q.filter(AuditLog.created_at < parse_iso(before))
        except ValueError:
            raise HTTPException(422, "before must be an ISO 8601 date-time")
    rows = q.order_by(AuditLog.created_at.desc()).limit(limit).all()
    ids = list({r.actor_id for r in rows if r.actor_id})
    names = {u.id: f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email
             for u in db.query(User).filter(User.id.in_(ids)).all()} if ids else {}
    return [{"id": r.id, "action": r.action, "actor_id": r.actor_id,
             "actor_name": names.get(r.actor_id, t(lang, "Deleted user" if r.actor_id is None else "Unknown")),
             "target_id": r.target_id, "detail": r.detail, "created_at": iso(r.created_at)}
            for r in rows]
