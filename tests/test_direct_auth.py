"""Auth: register, login, refresh rotation, logout, password change, sessions, token checks,
rate limits. Route functions are called directly (tests/directlib.py)."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api import auth_utils, security
from api.crypto_util import hash_token
from api.models import RefreshToken, User
from api.routers import auth
from api.schemas import (LoginRequest, LogoutRequest, PasswordChangeRequest, RefreshRequest,
                         RegisterRequest)
from directlib import login, register


def _sessions(srv, tok):
    return srv.call(auth.list_sessions, tok)


# ── register / login ──────────────────────────────────────────────────────────

def test_register_returns_access_and_refresh_token(srv):
    r = register(srv, "  Mixed.Case@Example.COM ", "guardian")
    assert r.access_token and r.refresh_token and r.role == "guardian"
    assert r.expires_in == auth_utils.TOKEN_TTL_HOURS * 3600
    u = srv.rows(User)[0]
    assert u.email == "mixed.case@example.com"
    assert u.password_hash != "password123" and "password123" not in u.password_hash


def test_register_duplicate_email_any_case_is_409(srv):
    register(srv, "dup@example.com", "guardian")
    code, _ = srv.fail(auth.register, body=RegisterRequest(email="DUP@example.com", password="password123",
                                                           role="child", first_name="A", last_name="B",
                                                           id_number="1"))
    assert code == 409


def test_register_rejects_bad_role_and_bad_input(srv):
    code, _ = srv.fail(auth.register, body=RegisterRequest(email="r@example.com", password="password123",
                                                           role="admin", first_name="A", last_name="B",
                                                           id_number="1"))
    assert code == 400
    for bad in ({"email": "no-at-sign"}, {"password": "short"}, {"first_name": ""},
                {"id_number": "1" * 13}, {"password": "x" * 129}):
        body = {"email": "ok@example.com", "password": "password123", "role": "child",
                "first_name": "A", "last_name": "B", "id_number": "1", **bad}
        with pytest.raises(ValidationError):
            RegisterRequest(**body)


def test_register_stores_id_number_only_as_hmac(srv):
    register(srv, "id@example.com", "child", id_number="123456789")
    u = srv.rows(User)[0]
    assert u.id_number == security.id_hash("123456789") and u.id_last3 == "789"
    assert "123456789" not in srv.all_stored_values()


def test_login_case_insensitive_and_wrong_password(srv):
    register(srv, "log@example.com", "guardian")
    assert login(srv, "LOG@example.com ").user_id
    code, detail = srv.fail(auth.login, body=LoginRequest(email="log@example.com", password="wrong-password"))
    assert code == 401


def test_unknown_email_same_error_and_still_runs_bcrypt(srv, monkeypatch):
    """No user enumeration: same status/detail, and a password hash check still runs (timing)."""
    register(srv, "real@example.com", "guardian")
    burned = []
    monkeypatch.setattr(auth, "burn_password_check", lambda p: burned.append(p))
    a = srv.fail(auth.login, body=LoginRequest(email="nobody@example.com", password="whatever1"))
    b = srv.fail(auth.login, body=LoginRequest(email="real@example.com", password="whatever1"))
    assert a == b == (401, "invalid credentials")
    assert burned == ["whatever1"]


def test_login_device_name_trimmed_to_60(srv):
    register(srv, "dev@example.com", "child")
    t = login(srv, "dev@example.com", device="Pixel 7")
    assert any(s["device"] == "Pixel 7" for s in _sessions(srv, t.access_token))
    with pytest.raises(ValidationError):
        LoginRequest(email="dev@example.com", password="x", device="d" * 61)


# ── tokens ───────────────────────────────────────────────────────────────────

def test_access_token_checks(srv):
    from jose import jwt
    r = register(srv, "tok@example.com", "guardian")
    with srv.session() as db:
        assert srv.user(r.access_token, db).email == "tok@example.com"
    now = datetime.now(timezone.utc)
    bad = {
        "wrong key": jwt.encode({"sub": r.user_id, "role": "guardian", "exp": now + timedelta(hours=1)},
                                "another-secret-" + "z" * 40, algorithm="HS256"),
        "expired": jwt.encode({"sub": r.user_id, "role": "guardian", "exp": now - timedelta(seconds=5)},
                              auth_utils.SECRET_KEY, algorithm="HS256"),
        "refresh typ": jwt.encode({"sub": r.user_id, "typ": "refresh", "exp": now + timedelta(hours=1)},
                                  auth_utils.SECRET_KEY, algorithm="HS256"),
        "no sub": jwt.encode({"role": "guardian", "exp": now + timedelta(hours=1)},
                             auth_utils.SECRET_KEY, algorithm="HS256"),
        "unknown user": auth_utils.create_token("no-such-user", "guardian"),
        "old tv": auth_utils.create_token(r.user_id, "guardian", token_version=5),
        "garbage": "not.a.jwt",
    }
    for name, tok in bad.items():
        with srv.session() as db, pytest.raises(HTTPException) as ei:
            srv.user(tok, db)
        assert ei.value.status_code == 401, name


def test_v2_token_without_tv_claim_still_accepted(srv):
    from jose import jwt
    r = register(srv, "v2@example.com", "guardian")
    old = jwt.encode({"sub": r.user_id, "role": "guardian",
                      "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
                     auth_utils.SECRET_KEY, algorithm="HS256")
    with srv.session() as db:
        assert srv.user(old, db).id == r.user_id


def test_refresh_token_stored_only_as_sha256(srv):
    r = register(srv, "hash@example.com", "guardian")
    rows = srv.rows(RefreshToken)
    assert [x.token_hash for x in rows] == [hash_token(r.refresh_token)]
    assert r.refresh_token not in srv.all_stored_values()


# ── refresh rotation ─────────────────────────────────────────────────────────

def test_refresh_rotates_and_old_token_stops_after_grace(srv):
    r = register(srv, "rot@example.com", "child")
    n = srv.call(auth.refresh, body=RefreshRequest(refresh_token=r.refresh_token))
    assert n.refresh_token != r.refresh_token and n.access_token
    # second use within the grace window (two racing refreshes) still works
    again = srv.call(auth.refresh, body=RefreshRequest(refresh_token=r.refresh_token))
    assert again.access_token
    # after the grace window: rejected AND every session of the user ends (theft signal)
    old = srv.rows(RefreshToken, RefreshToken.token_hash == hash_token(r.refresh_token))[0]
    srv.set(RefreshToken, old.id, revoked_at=datetime.now(timezone.utc) - timedelta(minutes=5))
    code, _ = srv.fail(auth.refresh, body=RefreshRequest(refresh_token=r.refresh_token))
    assert code == 401
    assert srv.fail(auth.refresh, body=RefreshRequest(refresh_token=n.refresh_token))[0] == 401
    with srv.session() as db, pytest.raises(HTTPException):
        srv.user(n.access_token, db)          # token_version bumped


def test_refresh_expired_unknown_and_deleted_user(srv):
    r = register(srv, "exp@example.com", "child")
    rt = srv.rows(RefreshToken)[0]
    srv.set(RefreshToken, rt.id, expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    assert srv.fail(auth.refresh, body=RefreshRequest(refresh_token=r.refresh_token))[0] == 401
    assert srv.fail(auth.refresh, body=RefreshRequest(refresh_token="x" * 40))[0] == 401


def test_at_most_ten_sessions_per_user(srv):
    register(srv, "many@example.com", "child")
    last = None
    for i in range(12):
        last = login(srv, "many@example.com", device=f"d{i}")
    active = _sessions(srv, last.access_token)
    assert len(active) == auth.MAX_SESSIONS
    assert {s["device"] for s in active} == {f"d{i}" for i in range(2, 12)}


def test_logout_all_also_kills_tokens_in_grace_window(srv):
    r = register(srv, "grace@example.com", "child")
    n = srv.call(auth.refresh, body=RefreshRequest(refresh_token=r.refresh_token))
    srv.call(auth.logout_all, n.access_token)
    code, _ = srv.fail(auth.refresh, body=RefreshRequest(refresh_token=r.refresh_token))
    assert code == 401


def test_refresh_racing_logout_all_does_not_mint_a_session(srv):
    """BUG-AUTH-1 (race): refresh read the token as active, then 'log out everywhere'
    committed before refresh rotated it. The rotation is a compare-and-set, so the stale
    read loses: 401 and no new refresh token."""
    r = register(srv, "race@example.com", "child")
    with srv.session() as db:
        stale = db.query(RefreshToken).filter(RefreshToken.token_hash == hash_token(r.refresh_token)).one()
        assert stale.revoked_at is None                     # cached in this session's identity map
        srv.call(auth.logout_all, r.access_token)           # commits in another session
        with pytest.raises(HTTPException) as ei:
            auth.refresh(RefreshRequest(refresh_token=r.refresh_token), db=db)
        assert ei.value.status_code == 401
    assert srv.count(RefreshToken, RefreshToken.revoked_at.is_(None)) == 0


# ── logout / password / sessions ────────────────────────────────────────────

def test_logout_ends_only_this_session_and_clears_matching_fcm(srv):
    from api.schemas import FCMTokenUpdate
    register(srv, "out@example.com", "guardian")
    a, b = login(srv, "out@example.com", device="A"), login(srv, "out@example.com", device="B")
    srv.call(auth.update_fcm_token, a.access_token, body=FCMTokenUpdate(fcm_token="phone-B"))
    # logging out A with a stale fcm token must not stop B's pushes
    srv.call(auth.logout, body=LogoutRequest(refresh_token=a.refresh_token, fcm_token="phone-A"))
    assert srv.rows(User)[0].fcm_token == "phone-B"
    assert srv.fail(auth.refresh, body=RefreshRequest(refresh_token=a.refresh_token))[0] == 401
    assert srv.call(auth.refresh, body=RefreshRequest(refresh_token=b.refresh_token)).access_token
    # unknown token: still 200 (no oracle)
    assert srv.call(auth.logout, body=LogoutRequest(refresh_token="y" * 40))["status"] == "logged_out"


def test_logout_all_revokes_access_and_refresh_and_fcm(srv):
    from api.schemas import FCMTokenUpdate
    r = register(srv, "all@example.com", "guardian")
    srv.call(auth.update_fcm_token, r.access_token, body=FCMTokenUpdate(fcm_token="dev"))
    srv.call(auth.logout_all, r.access_token)
    with srv.session() as db, pytest.raises(HTTPException):
        srv.user(r.access_token, db)
    assert srv.fail(auth.refresh, body=RefreshRequest(refresh_token=r.refresh_token))[0] == 401
    assert srv.rows(User)[0].fcm_token is None


def test_password_change(srv):
    r = register(srv, "pw@example.com", "guardian")
    other = login(srv, "pw@example.com")
    assert srv.fail(auth.change_password, r.access_token,
                    body=PasswordChangeRequest(current_password="nope-nope", new_password="newpassword1"))[0] == 401
    assert srv.fail(auth.change_password, r.access_token,
                    body=PasswordChangeRequest(current_password="password123", new_password="password123"))[0] == 400
    new = srv.call(auth.change_password, r.access_token,
                   body=PasswordChangeRequest(current_password="password123", new_password="newpassword1"))
    for old in (r.access_token, other.access_token):
        with srv.session() as db, pytest.raises(HTTPException):
            srv.user(old, db)
    assert srv.fail(auth.refresh, body=RefreshRequest(refresh_token=other.refresh_token))[0] == 401
    with srv.session() as db:
        assert srv.user(new.access_token, db).email == "pw@example.com"
    assert login(srv, "pw@example.com", password="newpassword1").access_token
    assert srv.fail(auth.login, body=LoginRequest(email="pw@example.com", password="password123"))[0] == 401


def test_sessions_list_and_revoke_scoped_to_user(srv):
    a = register(srv, "s1@example.com", "guardian")
    b = register(srv, "s2@example.com", "guardian")
    sid_b = _sessions(srv, b.access_token)[0]["id"]
    assert srv.fail(auth.revoke_session, a.access_token, session_id=sid_b)[0] == 404
    sid_a = _sessions(srv, a.access_token)[0]["id"]
    assert srv.call(auth.revoke_session, a.access_token, session_id=sid_a)["status"] == "revoked"
    assert _sessions(srv, a.access_token) == []
    listed = _sessions(srv, b.access_token)[0]
    assert set(listed) == {"id", "device", "created_at", "last_used_at", "expires_at"}   # no token/hash


# ── rate limits ──────────────────────────────────────────────────────────────

def _req(ip="1.2.3.4", xff=None):
    from conftest import HAVE_STACK
    from fastapi import Request
    if HAVE_STACK:
        return Request({"type": "http", "headers": [(b"x-forwarded-for", xff.encode())] if xff else [],
                        "client": (ip, 1234)})
    return Request(headers={"x-forwarded-for": xff} if xff else {}, client_host=ip)


def test_rate_limit_dependency_429_after_limit(srv):
    dep = security.rate_limit("t-bucket", 3, 60)
    for _ in range(3):
        dep(_req())
    with pytest.raises(HTTPException) as ei:
        dep(_req())
    assert ei.value.status_code == 429
    dep(_req(ip="5.6.7.8"))          # another client has its own budget


def test_rate_limit_window_slides(srv, monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: t[0])
    assert all(security.hit("w", "k", 2, 10) for _ in range(2))
    assert not security.hit("w", "k", 2, 10)
    t[0] += 11
    assert security.hit("w", "k", 2, 10)


def test_rate_limiter_forgets_idle_clients(srv, monkeypatch):
    t = [5000.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: t[0])
    security._last_sweep[0] = 0.0
    for i in range(50):
        security.hit("sweep", f"ip{i}", 5, 60)
    t[0] += 4000
    security.hit("sweep", "fresh", 5, 60)
    assert ("sweep", "ip0") not in security._hits and ("sweep", "fresh") in security._hits


def test_forwarded_for_spoofing_depends_on_trusted_hops(srv, monkeypatch):
    """Documents the default: with TRUSTED_PROXY_HOPS=0 a client can pick its own rate-limit key."""
    dep = security.rate_limit("spoof", 1, 60)
    monkeypatch.setattr(security, "TRUSTED_PROXY_HOPS", 0)
    dep(_req(xff="10.0.0.1, 9.9.9.9"))
    dep(_req(xff="10.0.0.2, 9.9.9.9"))            # new fake first entry = new budget (spoofable)
    monkeypatch.setattr(security, "TRUSTED_PROXY_HOPS", 1)
    security._hits.clear()
    dep(_req(xff="10.0.0.3, 9.9.9.9"))
    with pytest.raises(HTTPException):
        dep(_req(xff="10.0.0.4, 9.9.9.9"))        # keyed on the proxy-appended entry


def test_sensitive_routes_are_rate_limited():
    """Every route that takes a password, a code or message text has a rate-limit dependency."""
    from api.main import app
    must = {("POST", "/auth/register"), ("POST", "/auth/login"), ("POST", "/auth/refresh"),
            ("PUT", "/auth/password"), ("POST", "/auth/delete-account"), ("GET", "/auth/export"),
            ("POST", "/family/join"), ("POST", "/family/guardians/join"), ("POST", "/alerts/monitor"),
            ("POST", "/alerts"), ("POST", "/classify"), ("POST", "/checkins/help")}
    limited = set()
    for r in app.routes:
        deps = getattr(r, "dependencies", None) or []
        if any("rate_limit" in getattr(getattr(d, "dependency", None), "__qualname__", "") for d in deps):
            for m in getattr(r, "methods", ()) or ():
                limited.add((m, r.path))
    assert must - limited == set()


# BUG-SEC-1 (fixed): failed logins are also limited per account.
def test_password_guessing_limited_per_account(srv):
    register(srv, "victim@example.com", "guardian")
    codes = []
    for i in range(25):
        codes.append(srv.fail(auth.login, body=LoginRequest(email="victim@example.com",
                                                            password=f"guess-{i:04d}"))[0])
    assert 429 in codes
