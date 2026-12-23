"""Account deletion and data export (v3, GDPR-style rights of erasure and access)."""
import json

from fastapi import APIRouter, Depends
from ..errors import ApiError
from sqlalchemy.orm import Session

from ..access import audit, family_of_guardian, family_settings, guardians_of, is_owner
from ..auth_utils import verify_password
from ..database import get_db
from ..dependencies import get_current_user
from ..models import (Alert, AuditLog, CheckIn, DeviceToken, Family, FamilyGuardian, FamilyMember,
                      ModelFeedback, RefreshToken, RegisteredChild, User)
from ..schemas import AccountDeleteRequest
from ..security import masked, rate_limit
from ..timeutil import iso, utcnow

router = APIRouter(prefix="/auth", tags=["account"])


def delete_family_data(db: Session, family: Family) -> None:
    """Everything stored for a family. Children keep their own (now unlinked) accounts."""
    fid = family.id
    for model in (Alert, CheckIn, ModelFeedback, AuditLog, RegisteredChild, FamilyMember, FamilyGuardian,
                  DeviceToken):
        db.query(model).filter(model.family_id == fid).delete(synchronize_session=False)
    db.delete(family)


def delete_user(db: Session, user: User) -> dict:
    """Deletes the user and their data. Returns what happened, for the response."""
    done = {"family": None}
    if user.role == "guardian":
        family = family_of_guardian(db, user)
        if family and is_owner(family, user):
            co = (db.query(FamilyGuardian).filter(FamilyGuardian.family_id == family.id)
                  .order_by(FamilyGuardian.added_at).first())
            if co:   # the other parent keeps the family
                family.guardian_id = co.guardian_id
                db.delete(co)
                audit(db, family.id, None, "guardian.account_deleted", None, "ownership transferred")
                done["family"] = "transferred to the other guardian"
            else:
                delete_family_data(db, family)
                done["family"] = "deleted"
        elif family:
            db.query(FamilyGuardian).filter(FamilyGuardian.guardian_id == user.id).delete(
                synchronize_session=False)
            audit(db, family.id, None, "guardian.account_deleted", None)
            done["family"] = "left"
    else:
        for model in (Alert, CheckIn, ModelFeedback, DeviceToken):
            db.query(model).filter(model.child_id == user.id).delete(synchronize_session=False)
        m = db.query(FamilyMember).filter(FamilyMember.child_id == user.id).first()
        if m:
            audit(db, m.family_id, None, "child.account_deleted", None)
            done["family"] = "left"
        db.query(FamilyMember).filter(FamilyMember.child_id == user.id).delete(synchronize_session=False)
        db.query(RegisteredChild).filter(RegisteredChild.linked_child_id == user.id).update(
            {"linked_child_id": None}, synchronize_session=False)

    # Past actions stay in other families' audit logs, without the person's id.
    db.query(AuditLog).filter(AuditLog.actor_id == user.id).update({"actor_id": None}, synchronize_session=False)
    db.query(CheckIn).filter(CheckIn.guardian_id == user.id).update({"guardian_id": None}, synchronize_session=False)
    db.query(RefreshToken).filter(RefreshToken.user_id == user.id).delete(synchronize_session=False)
    db.delete(user)
    return done


@router.post("/delete-account", dependencies=[Depends(rate_limit("delete_account", 5, 3600))])
def delete_account(body: AccountDeleteRequest, current_user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """Permanent. Needs the password and confirm="DELETE". A guardian who owns a family with
    a co-guardian hands the family over; otherwise the family and all its alerts go too."""
    if not verify_password(body.password, current_user.password_hash):
        raise ApiError(401, "password is wrong", "wrong_password")
    done = delete_user(db, current_user)
    db.commit()
    return {"status": "deleted", **done}


@router.get("/export", dependencies=[Depends(rate_limit("export", 5, 3600))])
def export_data(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Everything stored about this account, as JSON. ID numbers are only ever stored hashed,
    so they appear masked. Includes stored message text (alerts are kept at most
    ALERT_RETENTION_DAYS days)."""
    u = current_user
    out = {
        "exported_at": utcnow().isoformat(),
        "account": {"id": u.id, "email": u.email, "role": u.role, "first_name": u.first_name,
                    "last_name": u.last_name, "id_number": masked(u.id_last3 or ""),
                    "created_at": iso(u.created_at), "push_notifications": bool(u.fcm_token),
                    "language": u.language or "en"},     # the stored push language
        "sessions": [{"device": r.device, "created_at": iso(r.created_at), "last_used_at": iso(r.last_used_at),
                      "expires_at": iso(r.expires_at), "revoked_at": iso(r.revoked_at)}
                     for r in db.query(RefreshToken).filter(RefreshToken.user_id == u.id).all()],
        "devices": [{"name": d.name, "created_at": iso(d.created_at), "last_heartbeat_at": iso(d.last_heartbeat_at),
                     "revoked_at": iso(d.revoked_at)}
                    for d in db.query(DeviceToken).filter(DeviceToken.child_id == u.id).all()],
    }

    def alert_row(a, with_note):
        row = {"id": a.id, "child_id": a.child_id, "timestamp": iso(a.timestamp), "source_app": a.source_app,
               "sender": a.sender, "message_text": a.message_text, "categories": a.categories,
               "severity": a.severity, "status": a.status, "repeated": bool(a.repeated)}
        if with_note:
            row["guardian_note"] = a.guardian_note
        return row

    def checkin_row(c):
        return {"id": c.id, "child_id": c.child_id, "initiator": c.initiator, "message": c.message,
                "response": c.response, "note": c.note, "created_at": iso(c.created_at),
                "responded_at": iso(c.responded_at)}

    if u.role == "guardian":
        family = family_of_guardian(db, u)
        if family:
            members = db.query(FamilyMember).filter(FamilyMember.family_id == family.id).all()
            kids = {k.id: k for k in db.query(User).filter(User.id.in_([m.child_id for m in members])).all()} \
                if members else {}
            out["family"] = {
                "id": family.id, "invite_code": family.invite_code, "is_owner": is_owner(family, u),
                "settings": family_settings(family),
                "guardians": [{"first_name": g.first_name, "last_name": g.last_name, "email": g.email}
                              for g in guardians_of(db, family)],
                "children": [{"id": k.id, "first_name": k.first_name, "last_name": k.last_name}
                             for k in kids.values()],
                "registered_children": [{"first_name": r.first_name, "last_name": r.last_name,
                                         "id_number": masked(r.id_last3 or "")}
                                        for r in db.query(RegisteredChild).filter(
                                            RegisteredChild.family_id == family.id).all()],
            }
            out["alerts"] = [alert_row(a, True) for a in
                             db.query(Alert).filter(Alert.family_id == family.id).order_by(Alert.timestamp).all()]
            out["checkins"] = [checkin_row(c) for c in
                               db.query(CheckIn).filter(CheckIn.family_id == family.id).all()]
            out["feedback"] = [{"verdict": f.verdict, "categories": f.categories, "severity": f.severity,
                                "text_shared": f.text is not None, "created_at": iso(f.created_at)}
                               for f in db.query(ModelFeedback).filter(ModelFeedback.family_id == family.id).all()]
            out["audit_log"] = [{"action": r.action, "by_me": r.actor_id == u.id, "target_id": r.target_id,
                                 "detail": r.detail, "created_at": iso(r.created_at)}
                                for r in db.query(AuditLog).filter(AuditLog.family_id == family.id)
                                .order_by(AuditLog.created_at).all()]
            audit(db, family.id, u, "data.export", u.id)
            db.commit()
    else:
        m = db.query(FamilyMember).filter(FamilyMember.child_id == u.id).first()
        out["family_id"] = m.family_id if m else None
        # The child's own data: flagged messages they received and their check-ins.
        # The guardian's private notes are not included.
        out["alerts"] = [alert_row(a, False) for a in
                         db.query(Alert).filter(Alert.child_id == u.id).order_by(Alert.timestamp).all()]
        out["checkins"] = [checkin_row(c) for c in db.query(CheckIn).filter(CheckIn.child_id == u.id).all()]
    # json round-trip: fail here, not half-way through streaming, if anything is not serialisable
    return json.loads(json.dumps(out, default=str))
