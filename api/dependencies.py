from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from jose import JWTError
from .database import get_db
from .models import User
from .auth_utils import decode_token

bearer = HTTPBearer()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    try:
        payload = decode_token(credentials.credentials)
        user_id: str = payload["sub"]
        token_version = int(payload.get("tv", 0))
    except (JWTError, KeyError, TypeError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token")
    if payload.get("typ", "access") != "access":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user not found")
    # Tokens issued before a password change / "log out everywhere" stop working.
    if token_version != (user.token_version or 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session revoked, please sign in again")
    return user


# ── Round 3: child device tokens ─────────────────────────────────────────────

def _device_user(raw: str, scope: str, db: Session):
    """(child, device) for a valid device token with `scope`, else 401."""
    from .crypto_util import hash_token
    from .devices import LAST_USED_EVERY, has_scope
    from .models import DeviceToken, FamilyMember
    from .timeutil import as_utc, utcnow

    dev = db.query(DeviceToken).filter(DeviceToken.token_hash == hash_token(raw)).first()
    if not dev or dev.revoked_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "device token revoked, please sign in again")
    if not has_scope(dev.scopes, scope):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "this device token cannot do that")
    child = db.query(User).filter(User.id == dev.child_id).first()
    if not child or child.role != "child":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "device token revoked, please sign in again")
    member = db.query(FamilyMember).filter(FamilyMember.child_id == child.id).first()
    if member and member.family_id != dev.family_id:
        # The child moved to another family: this phone was paired with the old one.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "device token revoked, please sign in again")
    now = utcnow()
    if dev.last_used_at is None or now - as_utc(dev.last_used_at) > LAST_USED_EVERY:
        dev.last_used_at = now
        db.commit()
    return child, dev


def child_device_auth(scope: str):
    """Dependency for the child-phone endpoints. Accepts a device token (cbgd_..., scoped,
    long-lived, revocable) or a normal access token (older apps, the child's own UI).
    Returns the child User; request.state.device is the DeviceToken row or None."""
    from .devices import is_device_token

    def dep(request: Request, credentials: HTTPAuthorizationCredentials = Depends(bearer),
            db: Session = Depends(get_db)) -> User:
        raw = credentials.credentials
        if is_device_token(raw):
            child, dev = _device_user(raw, scope, db)
            request.state.device = dev
            return child
        request.state.device = None
        return get_current_user(credentials, db)
    return dep


def current_device(request: Request):
    return getattr(request.state, "device", None)
