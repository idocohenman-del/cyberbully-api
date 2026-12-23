import os
import secrets
import string
from fastapi import APIRouter, Depends, HTTPException
from ..errors import ApiError
from sqlalchemy.orm import Session
from ..access import audit, family_of_guardian, require_family
from ..database import get_db
from ..models import Family, FamilyMember, RegisteredChild, User
from ..schemas import FamilyCreateResponse, FamilyJoinRequest, RegisteredChildRequest, RegisteredChildResponse
from ..dependencies import get_current_user
from ..i18n import get_lang
from ..security import id_hash, id_last3, masked, rate_limit

router = APIRouter(prefix="/family", tags=["family"])

MAX_REGISTERED_CHILDREN = int(os.getenv("MAX_REGISTERED_CHILDREN", "20"))   # storage abuse guard


def _gen_code(length: int = 8) -> str:
    return "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(length))


@router.post("/create", response_model=FamilyCreateResponse, status_code=201)
def create_family(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "guardian":
        raise ApiError(403, "only guardians can create a family", "guardian_only")

    # Owner or co-guardian: return the family they already belong to.
    existing = family_of_guardian(db, current_user)
    if existing:
        return FamilyCreateResponse(family_id=existing.id, invite_code=existing.invite_code)

    for _ in range(10):
        code = _gen_code()
        if not db.query(Family).filter(Family.invite_code == code).first():
            break

    family = Family(guardian_id=current_user.id, invite_code=code)
    db.add(family)
    db.commit()
    db.refresh(family)
    return FamilyCreateResponse(family_id=family.id, invite_code=family.invite_code)


@router.post("/join", status_code=200, dependencies=[Depends(rate_limit("join", 10, 600))])
def join_family(
    body: FamilyJoinRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "child":
        raise ApiError(403, "only child accounts can join a family", "child_only")

    family = db.query(Family).filter(Family.invite_code == body.invite_code.strip().upper()).first()
    if not family:
        raise ApiError(404, "invite code not found", "invite_not_found")

    # One family per child: otherwise alerts would go to whichever family was found first.
    other = db.query(FamilyMember).filter(FamilyMember.child_id == current_user.id,
                                          FamilyMember.family_id != family.id).first()
    if other:
        raise ApiError(409, "You are already linked to another family. "
                            "Ask that guardian to remove you first.", "already_in_family")

    already = db.query(FamilyMember).filter(
        FamilyMember.family_id == family.id,
        FamilyMember.child_id == current_user.id,
    ).first()
    if already:
        return {"status": "already_joined", "family_id": family.id}

    # Verification can only be switched off on the server (local testing), never by the app.
    if os.getenv("ALLOW_UNVERIFIED_JOIN") != "1":
        registered = db.query(RegisteredChild).filter(
            RegisteredChild.family_id == family.id
        ).all()
        if not registered:
            raise ApiError(
                403, "Your guardian has to add your profile (name + ID) before you can join.",
                "profile_missing")
        if registered:
            child_id_number = current_user.id_number or ""
            match = next((r for r in registered
                          if r.id_number == child_id_number and not r.linked_child_id), None)
            if not match:
                raise ApiError(
                    403,
                    "Your ID number does not match any child registered by the guardian. "
                    "Ask your guardian to add your profile first.",
                    "id_mismatch",
                )
            match.linked_child_id = current_user.id
            db.commit()

    db.add(FamilyMember(family_id=family.id, child_id=current_user.id))
    db.commit()
    return {"status": "joined", "family_id": family.id}


@router.get("/members")
def list_members(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    lang: str = Depends(get_lang),
):
    family = require_family(db, current_user)

    members = db.query(FamilyMember).filter(FamilyMember.family_id == family.id).all()
    from .devices import child_protection     # Round 3: is each child's phone protecting?
    health = child_protection(db, family.id, [m.child_id for m in members], lang)
    children = []
    for m in members:
        child = db.query(User).filter(User.id == m.child_id).first()
        if child:
            h = health.get(child.id) or {}
            children.append({
                "id":         child.id,
                "email":      child.email,
                "first_name": child.first_name or "Unknown",
                "last_name":  child.last_name  or "",
                # Round 3 (additive)
                "protection_on":     h.get("protection_on"),
                "protection":        h.get("state", "unknown"),
                "protection_reasons": h.get("reasons", []),
                "protection_reason_codes": h.get("reason_codes", []),
                "last_heartbeat_at": h.get("last_heartbeat_at"),
                "devices":           h.get("devices", 0),
            })

    return {
        "family_id":   family.id,
        "invite_code": family.invite_code,
        "children":    children,
    }


@router.delete("/members/{child_id}", status_code=200)
def remove_child(
    child_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    family = require_family(db, current_user)

    member = db.query(FamilyMember).filter(
        FamilyMember.family_id == family.id,
        FamilyMember.child_id == child_id,
    ).first()
    if not member:
        raise ApiError(404, "child not found in your family", "child_not_in_family")

    db.delete(member)
    from .devices import revoke_child_devices
    revoke_child_devices(db, child_id, "guardian", family.id)    # the phone stops sending to this family
    rc = db.query(RegisteredChild).filter(RegisteredChild.linked_child_id == child_id,
                                          RegisteredChild.family_id == family.id).first()
    if rc:
        rc.linked_child_id = None
    audit(db, family.id, current_user, "child.remove", child_id)
    db.commit()
    return {"status": "removed"}


@router.get("/child-status")
def child_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "child":
        raise ApiError(403, "children only", "child_only")

    member = db.query(FamilyMember).filter(FamilyMember.child_id == current_user.id).first()
    if not member:
        raise ApiError(404, "not linked to any family", "not_linked")

    return {"family_id": member.family_id, "linked": True}


@router.post("/registered-children", response_model=RegisteredChildResponse, status_code=201)
def add_registered_child(
    body: RegisteredChildRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    family = require_family(db, current_user, missing_status=400)
    if db.query(RegisteredChild).filter(RegisteredChild.family_id == family.id).count() >= MAX_REGISTERED_CHILDREN:
        raise ApiError(409, f"a family can register at most {MAX_REGISTERED_CHILDREN} children; "
                            "remove one first", "too_many_children")

    rc = RegisteredChild(
        family_id=family.id,
        first_name=body.first_name.strip(),
        last_name=body.last_name.strip(),
        id_number=id_hash(body.id_number),
        id_last3=id_last3(body.id_number),
    )
    db.add(rc)
    db.flush()
    audit(db, family.id, current_user, "registered_child.add", rc.id)
    db.commit()
    db.refresh(rc)
    return RegisteredChildResponse(id=rc.id, first_name=rc.first_name, last_name=rc.last_name,
                                   id_number=masked(rc.id_last3), linked_child_id=rc.linked_child_id)


@router.get("/registered-children")
def list_registered_children(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    family = family_of_guardian(db, current_user)
    if not family:
        return []

    children = db.query(RegisteredChild).filter(RegisteredChild.family_id == family.id).all()
    return [
        {
            "id":         rc.id,
            "first_name": rc.first_name,
            "last_name":  rc.last_name,
            "id_number":  masked(rc.id_last3),
            "linked":     rc.linked_child_id is not None,
        }
        for rc in children
    ]


@router.delete("/registered-children/{rc_id}", status_code=200)
def remove_registered_child(
    rc_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    family = require_family(db, current_user)

    rc = db.query(RegisteredChild).filter(
        RegisteredChild.id == rc_id,
        RegisteredChild.family_id == family.id,
    ).first()
    if not rc:
        raise ApiError(404, "registered child not found", "not_found")

    db.delete(rc)
    audit(db, family.id, current_user, "registered_child.remove", rc_id)
    db.commit()
    return {"status": "removed"}
