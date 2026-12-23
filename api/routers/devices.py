"""Child phones (Round 3): long-lived revocable device tokens and protection health.

  POST   /devices/register     child (access token)   -> a device token for the native sender
  POST   /devices/heartbeat    child phone            health report every ~6 h; returns the phone's config
  DELETE /devices/me           child phone            this phone signs out (revokes its own token)
  GET    /family/devices       guardian               every child phone with its protection state
  DELETE /family/devices/{id}  guardian               revoke a phone (lost, sold, replaced)

See api/devices.py for the token design. Nothing here stores or returns message data.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from ..errors import ApiError
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..access import audit, child_membership, children_names, family_settings, require_family
from ..crypto_util import hash_token
from ..database import get_db
from ..dependencies import child_device_auth, current_device, get_current_user
from ..devices import MAX_DEVICES_PER_CHILD, SCOPES, new_device_token, protection_state
from ..i18n import get_lang, t
from ..models import DeviceToken, Family, User
from ..security import rate_limit
from ..timeutil import iso, parse_iso, utcnow

router = APIRouter(tags=["devices"])


class DeviceRegister(BaseModel):
    name:     Optional[str] = Field(default=None, max_length=60)    # "Pixel 7"
    replaces: Optional[str] = Field(default=None, max_length=64)    # this phone's previous device_id


class HeartbeatRequest(BaseModel):
    """What the native pipeline reports (Pipeline.kt). Booleans and counters only."""
    notification_access:         Optional[bool] = None
    listener_connected:          Optional[bool] = None
    battery_optimization_exempt: Optional[bool] = None
    queued:          int = Field(default=0, ge=0, le=100000)
    sent_since_last: int = Field(default=0, ge=0, le=10_000_000)
    last_sent_at:    Optional[str] = Field(default=None, max_length=40)
    app_version:     Optional[str] = Field(default=None, max_length=40)
    android_sdk:     Optional[int] = Field(default=None, ge=1, le=200)


def _hb(d: DeviceToken) -> dict:
    return {"last_heartbeat_at": d.last_heartbeat_at, "notification_access": d.notification_access,
            "listener_connected": d.listener_connected, "battery_exempt": d.battery_exempt,
            "queued": d.queued}


def device_out(d: DeviceToken, names: dict = None, now=None, lang: str = "en") -> dict:
    return {"id": d.id, "child_id": d.child_id, "child_first_name": (names or {}).get(d.child_id),
            "name": d.name or t(lang, "This phone (older app)" if d.token_hash is None else "Phone"),
            "paired": d.token_hash is not None, "created_at": iso(d.created_at),
            "last_used_at": iso(d.last_used_at), "last_heartbeat_at": iso(d.last_heartbeat_at),
            "app_version": d.app_version, "android_sdk": d.android_sdk,
            "protection": protection_state(_hb(d), now or utcnow(), lang)}


def active_devices(db: Session, family_id: str, child_ids=None) -> list:
    q = db.query(DeviceToken).filter(DeviceToken.family_id == family_id, DeviceToken.revoked_at.is_(None))
    if child_ids is not None:
        q = q.filter(DeviceToken.child_id.in_(list(child_ids)))
    return q.order_by(DeviceToken.created_at).all()


_RANK = {"on": 0, "attention": 1, "off": 2, "silent": 3, "unknown": 4}


def child_protection(db: Session, family_id: str, child_ids, lang: str = "en") -> dict:
    """{child_id: {state, protection_on, reasons, reason_codes, last_heartbeat_at, devices}} for
    the members list. With several phones, the best-protected one wins (any working phone = protected)."""
    now = utcnow()
    out = {cid: {"state": "unknown", "protection_on": None,
                 "reasons": [t(lang, "The phone has not reported yet.")], "reason_codes": ["not_reported"],
                 "last_heartbeat_at": None, "devices": 0} for cid in child_ids}
    for d in active_devices(db, family_id, child_ids):
        cur = out[d.child_id]
        cur["devices"] += 1
        p = protection_state(_hb(d), now, lang)
        if _RANK[p["state"]] < _RANK[cur["state"]] or (
                p["state"] == cur["state"] and iso(d.last_heartbeat_at) and
                (cur["last_heartbeat_at"] or "") < iso(d.last_heartbeat_at)):
            cur.update(p)
            cur["last_heartbeat_at"] = iso(d.last_heartbeat_at)
    return out


def revoke_child_devices(db: Session, child_id: str, by: str, family_id: str = None) -> int:
    q = db.query(DeviceToken).filter(DeviceToken.child_id == child_id, DeviceToken.revoked_at.is_(None))
    if family_id:
        q = q.filter(DeviceToken.family_id == family_id)
    return q.update({"revoked_at": utcnow(), "revoked_by": by}, synchronize_session=False)


# ── child phone ───────────────────────────────────────────────────────────────

@router.post("/devices/register", status_code=201,
             dependencies=[Depends(rate_limit("device_register", 10, 3600))])
def register_device(body: DeviceRegister, current_user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Needs the child's normal access token (a device token cannot make more device tokens).
    The token is shown once: the app hands it to the native sender and keeps it in
    private app storage. Send `replaces` with this phone's old device_id when re-pairing."""
    member = child_membership(db, current_user)
    now = utcnow()
    if body.replaces:
        db.query(DeviceToken).filter(DeviceToken.id == body.replaces, DeviceToken.child_id == current_user.id,
                                     DeviceToken.revoked_at.is_(None)) \
            .update({"revoked_at": now, "revoked_by": "child"}, synchronize_session=False)
    raw = new_device_token()
    dev = DeviceToken(child_id=current_user.id, family_id=member.family_id, token_hash=hash_token(raw),
                      name=(body.name or "").strip()[:60] or None, scopes=",".join(SCOPES),
                      created_at=now, last_used_at=now)
    db.add(dev)
    db.flush()
    # Status-only rows of this child (older app) are replaced by the real device.
    db.query(DeviceToken).filter(DeviceToken.child_id == current_user.id, DeviceToken.token_hash.is_(None),
                                 DeviceToken.revoked_at.is_(None)) \
        .update({"revoked_at": now, "revoked_by": "system"}, synchronize_session=False)
    paired = (db.query(DeviceToken)
              .filter(DeviceToken.child_id == current_user.id, DeviceToken.token_hash.isnot(None),
                      DeviceToken.revoked_at.is_(None))
              .order_by(DeviceToken.created_at.desc()).all())
    for old in paired[MAX_DEVICES_PER_CHILD:]:
        old.revoked_at, old.revoked_by = now, "system"
    audit(db, member.family_id, current_user, "device.pair", dev.id, (dev.name or "")[:60] or None)
    db.commit()
    return {"device_id": dev.id, "device_token": raw, "scopes": list(SCOPES), "created_at": iso(dev.created_at)}


@router.post("/devices/heartbeat", dependencies=[Depends(rate_limit("heartbeat", 30, 3600))])
def heartbeat(body: HeartbeatRequest, request: Request,
              current_user: User = Depends(child_device_auth("heartbeat")), db: Session = Depends(get_db)):
    """Health report from the child's phone. Returns the phone's config, so the phone
    refreshes its app filter on the same radio wake-up (no extra request)."""
    member = child_membership(db, current_user)
    dev = current_device(request)
    if dev is None:
        # Older app with a normal access token: keep one status-only row for this child.
        dev = (db.query(DeviceToken)
               .filter(DeviceToken.child_id == current_user.id, DeviceToken.family_id == member.family_id,
                       DeviceToken.token_hash.is_(None), DeviceToken.revoked_at.is_(None)).first())
        if dev is None:
            dev = DeviceToken(child_id=current_user.id, family_id=member.family_id, token_hash=None,
                              scopes="")
            db.add(dev)
    now = utcnow()
    dev.last_heartbeat_at = now
    dev.notification_access = body.notification_access
    dev.listener_connected = body.listener_connected
    dev.battery_exempt = body.battery_optimization_exempt
    dev.queued = body.queued
    dev.app_version = (body.app_version or None) and body.app_version[:40]
    dev.android_sdk = body.android_sdk
    if body.last_sent_at:
        try:
            dev.last_sent_at = parse_iso(body.last_sent_at)
        except ValueError:
            pass
    p = protection_state(_hb(dev), now)
    if p["protection_on"]:
        dev.health_notified_state = None       # fixed: a future problem notifies again
    family = db.query(Family).filter(Family.id == member.family_id).first()
    s = family_settings(family)
    db.commit()
    return {"status": "ok", "protection": p["state"],
            "config": {"monitored_apps": s["monitored_apps"], "checkins_enabled": s["checkins_enabled"]},
            "server_time": now.isoformat()}


@router.delete("/devices/me")
def unpair_self(request: Request, current_user: User = Depends(child_device_auth("heartbeat")),
                db: Session = Depends(get_db)):
    """The child signs out on this phone: its device token stops working."""
    dev = current_device(request)
    if dev is None:
        raise HTTPException(400, "send this phone's device token")
    dev.revoked_at, dev.revoked_by = utcnow(), "child"
    db.commit()
    return {"status": "revoked"}


# ── guardian ──────────────────────────────────────────────────────────────────

@router.get("/family/devices")
def list_devices(current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
                 lang: str = Depends(get_lang)):
    family = require_family(db, current_user)
    names = children_names(db, family)
    now = utcnow()
    return [device_out(d, names, now, lang) for d in active_devices(db, family.id) if d.child_id in names]


@router.delete("/family/devices/{device_id}")
def revoke_device(device_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Lost or replaced phone: its token stops working at once. The child signs in again
    on the new phone to pair it."""
    family = require_family(db, current_user)
    dev = db.query(DeviceToken).filter(DeviceToken.id == device_id, DeviceToken.family_id == family.id,
                                       DeviceToken.revoked_at.is_(None)).first()
    if not dev:
        raise ApiError(404, "device not found", "not_found")
    dev.revoked_at, dev.revoked_by = utcnow(), "guardian"
    audit(db, family.id, current_user, "device.revoke", dev.id)
    db.commit()
    return {"status": "revoked"}
