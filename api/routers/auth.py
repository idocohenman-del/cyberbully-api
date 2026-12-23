from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from ..errors import ApiError
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..auth_utils import (REFRESH_TTL_DAYS, TOKEN_TTL_HOURS, burn_password_check, create_token,
                          hash_password, verify_password)
from ..crypto_util import hash_token, new_token
from ..database import get_db
from ..dependencies import get_current_user
from ..i18n import header_lang, normalize
from ..models import RefreshToken, User
from ..schemas import (FCMTokenUpdate, LoginRequest, LogoutRequest, PasswordChangeRequest, RefreshRequest,
                       RegisterRequest, TokenResponse)
from ..security import hit, id_hash, id_last3, is_limited, rate_limit, reset, retry_after
from ..timeutil import as_utc, iso, utcnow

router = APIRouter(prefix="/auth", tags=["auth"])

# Two refreshes racing (app resumed while a background call refreshes) both succeed
# within this window. An already-used token coming back later = probably stolen:
# every session of that user is ended.
REUSE_GRACE = timedelta(seconds=60)
MAX_SESSIONS = 10   # per user; the oldest are revoked beyond this


def issue_session(db: Session, user: User, device: str = None) -> TokenResponse:
    """New access token + new refresh token. Commits."""
    raw = new_token()
    now = utcnow()
    db.add(RefreshToken(user_id=user.id, token_hash=hash_token(raw), device=(device or None) and device[:60],
                        created_at=now, expires_at=now + timedelta(days=REFRESH_TTL_DAYS)))
    db.flush()
    active = (db.query(RefreshToken)
              .filter(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
              .order_by(RefreshToken.created_at.desc()).all())
    for old in active[MAX_SESSIONS:]:
        old.revoked_at = now
    db.commit()
    return TokenResponse(access_token=create_token(user.id, user.role, user.token_version or 0),
                         role=user.role, user_id=user.id, refresh_token=raw,
                         expires_in=TOKEN_TTL_HOURS * 3600)


def revoke_all_sessions(db: Session, user: User) -> None:
    """Ends every session: refresh tokens revoked, access tokens invalid (token_version+1)."""
    now = utcnow()
    (db.query(RefreshToken)
     .filter(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
     .update({"revoked_at": now}, synchronize_session=False))
    # BUG-AUTH-1: a token rotated moments ago is already revoked, but its reuse grace window
    # would still mint a session. Un-flag it so it is just "revoked" (plain 401).
    (db.query(RefreshToken)
     .filter(RefreshToken.user_id == user.id, RefreshToken.rotated.is_(True),
             RefreshToken.revoked_at >= now - REUSE_GRACE)
     .update({"rotated": False}, synchronize_session=False))
    user.token_version = (user.token_version or 0) + 1
    # A child's paired phones too (BUG-DEV-1): "log out everywhere" / password change must
    # also stop a stolen or old phone from sending in the child's name.
    from ..models import DeviceToken
    (db.query(DeviceToken)
     .filter(DeviceToken.child_id == user.id, DeviceToken.revoked_at.is_(None),
             DeviceToken.token_hash.isnot(None))
     .update({"revoked_at": now, "revoked_by": "system"}, synchronize_session=False))


@router.post("/register", response_model=TokenResponse, status_code=201,
             dependencies=[Depends(rate_limit("register", 5, 600))])
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    if body.role not in ("guardian", "child"):
        raise ApiError(400, "role must be 'guardian' or 'child'", "invalid_role")
    if db.query(User).filter(func.lower(User.email) == body.email).first():
        raise ApiError(409, "email already registered", "email_taken")

    user = User(
        email=body.email,
        password_hash=hash_password(body.password),
        role=body.role,
        first_name=body.first_name.strip(),
        last_name=body.last_name.strip(),
        id_number=id_hash(body.id_number),
        id_last3=id_last3(body.id_number),
        token_version=0,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return issue_session(db, user)


@router.post("/login", response_model=TokenResponse,
             dependencies=[Depends(rate_limit("login", 10, 300))])
def login(body: LoginRequest, db: Session = Depends(get_db), lang=Depends(header_lang)):
    # Per-account limit on FAILED logins (rotating IPs can't brute-force one password;
    # a user who logs in correctly is never slowed down).
    email_key = body.email.strip().lower()
    if is_limited("login_fail", email_key, 10, 900):
        raise ApiError(429, "too many failed logins for this account, try again later", "login_locked",
                       headers={"Retry-After": str(retry_after("login_fail", email_key, 900))})
    user = db.query(User).filter(func.lower(User.email) == body.email.strip().lower()).first()
    if not user:
        burn_password_check(body.password)     # same timing as a wrong password
        hit("login_fail", email_key, 10, 900)
        raise ApiError(401, "invalid credentials", "invalid_credentials")
    if not verify_password(body.password, user.password_hash):
        hit("login_fail", email_key, 10, 900)
        raise ApiError(401, "invalid credentials", "invalid_credentials")
    reset("login_fail", email_key)     # old typos no longer count towards the lock
    if isinstance(lang, str) and lang != user.language:   # Accept-Language sent: pushes follow it
        user.language = lang
    return issue_session(db, user, body.device)


@router.post("/refresh", response_model=TokenResponse,
             dependencies=[Depends(rate_limit("refresh", 30, 300))])
def refresh(body: RefreshRequest, db: Session = Depends(get_db)):
    """Swap a refresh token for a new access token AND a new refresh token (rotation).
    Store the new refresh token; the old one stops working."""
    rt = db.query(RefreshToken).filter(RefreshToken.token_hash == hash_token(body.refresh_token)).first()
    if not rt:
        raise ApiError(401, "invalid refresh token", "invalid_refresh_token")
    now = utcnow()
    user = db.query(User).filter(User.id == rt.user_id).first()
    if not user:
        raise ApiError(401, "invalid refresh token", "invalid_refresh_token")
    if rt.revoked_at is None and as_utc(rt.expires_at) > now:
        # Atomic compare-and-set: only one request can flip an active token to rotated. A loser
        # (concurrent refresh, or a logout-all that committed first) re-reads and falls through
        # to the revoked-token rules below instead of minting a session from a stale read.
        won = (db.query(RefreshToken)
               .filter(RefreshToken.id == rt.id, RefreshToken.revoked_at.is_(None))
               .update({"revoked_at": now, "rotated": True, "last_used_at": now},
                       synchronize_session=False))
        if won == 1:
            return issue_session(db, user, rt.device)
        db.refresh(rt)
    if rt.revoked_at is not None:
        if rt.rotated and now - as_utc(rt.revoked_at) <= REUSE_GRACE:
            return issue_session(db, user, rt.device)
        if rt.rotated:
            revoke_all_sessions(db, user)
            db.commit()
        raise ApiError(401, "refresh token already used or revoked, please sign in again", "refresh_reused")
    raise ApiError(401, "session expired, please sign in again", "session_expired")


@router.post("/logout", status_code=200)
def logout(body: LogoutRequest, db: Session = Depends(get_db)):
    """Ends this device's session. Works with an expired access token: holding the
    refresh token is the proof. Send this device's fcm_token to also stop pushes to
    it (only cleared if it is still the stored one, so another device keeps its pushes)."""
    rt = db.query(RefreshToken).filter(RefreshToken.token_hash == hash_token(body.refresh_token)).first()
    if rt and rt.revoked_at is None:
        rt.revoked_at = utcnow()
        if body.fcm_token:
            user = db.query(User).filter(User.id == rt.user_id).first()
            if user and user.fcm_token == body.fcm_token:
                user.fcm_token = None
        db.commit()
    return {"status": "logged_out"}


@router.post("/logout-all", status_code=200)
def logout_all(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """'Sign out everywhere' (lost phone). Every access and refresh token stops working."""
    revoke_all_sessions(db, current_user)
    current_user.fcm_token = None
    from .devices import revoke_child_devices     # lost phone: its device token stops too
    revoke_child_devices(db, current_user.id, "child")
    db.commit()
    return {"status": "logged_out_everywhere"}


@router.put("/password", response_model=TokenResponse,
            dependencies=[Depends(rate_limit("password", 5, 600))])
def change_password(body: PasswordChangeRequest, current_user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Changes the password and ends every other session. Returns a fresh session for
    this device (store the new tokens)."""
    if not verify_password(body.current_password, current_user.password_hash):
        raise ApiError(401, "current password is wrong", "wrong_password")
    if body.new_password == body.current_password:
        raise ApiError(400, "the new password must be different", "same_password")
    current_user.password_hash = hash_password(body.new_password)
    revoke_all_sessions(db, current_user)
    db.flush()
    return issue_session(db, current_user)


@router.get("/sessions")
def list_sessions(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = utcnow()
    rows = (db.query(RefreshToken)
            .filter(RefreshToken.user_id == current_user.id, RefreshToken.revoked_at.is_(None))
            .order_by(RefreshToken.created_at.desc()).all())
    return [{"id": r.id, "device": r.device, "created_at": iso(r.created_at),
             "last_used_at": iso(r.last_used_at), "expires_at": iso(r.expires_at)}
            for r in rows if as_utc(r.expires_at) > now]


@router.delete("/sessions/{session_id}", status_code=200)
def revoke_session(session_id: str, current_user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    r = db.query(RefreshToken).filter(RefreshToken.id == session_id,
                                      RefreshToken.user_id == current_user.id).first()
    if not r:
        raise ApiError(404, "session not found", "not_found")
    if r.revoked_at is None:
        r.revoked_at = utcnow()
        db.commit()
    return {"status": "revoked"}


@router.put("/fcm-token", status_code=200)
def update_fcm_token(
    body: FCMTokenUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    header=Depends(header_lang),
):
    """Stores this device's push token and the language its pushes are written in:
    body `language` ("en"/"he"), else the Accept-Language header, else unchanged."""
    values = {"fcm_token": body.fcm_token}
    lang = normalize(body.language) if body.language else (header if isinstance(header, str) else None)
    if lang:
        values["language"] = lang
    # One phone, one account: a push token belongs to whoever registered it last. Otherwise a
    # phone handed from a guardian to a child (sign-out that never reached the server) would
    # keep getting the guardian's alert pushes.
    db.query(User).filter(User.fcm_token == body.fcm_token, User.id != current_user.id) \
        .update({"fcm_token": None}, synchronize_session=False)
    db.query(User).filter(User.id == current_user.id).update(values)
    db.commit()
    return {"status": "updated", "language": lang or current_user.language or "en"}
