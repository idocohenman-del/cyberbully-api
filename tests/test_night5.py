"""Night round server5: ops line, machine error codes, weekly summary, security pass, indexes."""
import logging
import re
from datetime import timedelta

import pytest

from api import ops
from api.models import Alert
from api.timeutil import utcnow
from directlib import family_with_child, monitor, register, verdict


# ── 1. ops line ──────────────────────────────────────────────────────────────

OPS_RE = re.compile(r"^ops: disk_used_pct=(-?\d+) db_bytes=(-?\d+) model_dir=(\S+) "
                    r"users=(-?\d+) alerts_30d=(-?\d+)$")


def test_ops_line_format_and_counts(srv):
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult"))
    monitor(srv, f["k"], "u r dumb")
    line = srv.run(ops.ops_line)
    m = OPS_RE.match(line)
    assert m, line
    pct, size, model, users, alerts = m.groups()
    assert 0 <= int(pct) <= 100
    assert int(size) >= 0
    assert model == "no-model"                       # MODEL_DIR's folder name only, never a path
    assert int(users) == 2 and int(alerts) == 1


def test_ops_line_has_no_personal_data(srv):
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult"))
    monitor(srv, f["k"], "secret words here")
    line = srv.run(ops.ops_line)
    for bad in ("@", "example.com", "secret", f["g_id"], f["k_id"], f["family_id"], "/"):
        assert bad not in line


def test_ops_alerts_30d_leaves_out_old_and_test_alerts(srv):
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult"))
    monitor(srv, f["k"], "one")
    monitor(srv, f["k"], "two", sender="x")
    a, b = srv.rows(Alert)
    srv.set(Alert, a.id, timestamp=utcnow() - timedelta(days=31))
    srv.set(Alert, b.id, is_test=True)
    assert srv.run(ops.snapshot)["alerts_30d"] == 0


def test_ops_logged_once_a_day(srv, caplog):
    ops._last_logged[0] = None
    now = utcnow()
    with caplog.at_level(logging.INFO, logger="api.ops"):
        assert srv.run(ops.maybe_log_ops, now) is not None
        assert srv.run(ops.maybe_log_ops, now + timedelta(hours=23)) is None
        assert srv.run(ops.maybe_log_ops, now + timedelta(hours=24, minutes=1)) is not None
    lines = [r.getMessage() for r in caplog.records if r.name == "api.ops"]
    assert len(lines) == 2 and all(OPS_RE.match(x) for x in lines)


def test_ops_runs_from_the_background_jobs(srv, monkeypatch, caplog):
    from api import jobs
    ops._last_logged[0] = None
    with caplog.at_level(logging.INFO, logger="api.ops"):
        jobs.run_jobs_once()
        jobs.run_jobs_once()
    assert len([r for r in caplog.records if r.name == "api.ops"]) == 1


def test_ops_snapshot_never_raises(srv, monkeypatch):
    def boom(*a, **k):
        raise OSError("no disk")
    monkeypatch.setattr(ops.shutil, "disk_usage", boom)
    monkeypatch.setattr(ops, "db_path", lambda: None)
    s = srv.run(ops.snapshot)
    assert s["disk_used_pct"] == -1 and s["db_bytes"] == -1


# ── 2. machine error codes ───────────────────────────────────────────────────

import ast  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from pathlib import Path  # noqa: E402

from fastapi import HTTPException  # noqa: E402

from api import errors, security  # noqa: E402
from api.crypto_util import hash_token  # noqa: E402
from api.models import RefreshToken  # noqa: E402
from api.routers import alerts, auth, checkins, family, family_admin  # noqa: E402
from api.schemas import (CheckInCreate, FamilyJoinRequest, GuardianJoinRequest, LoginRequest,  # noqa: E402
                         PasswordChangeRequest, RefreshRequest, RegisteredChildRequest, RegisterRequest)


def err(srv, fn, token=None, **kw):
    """(status, detail, code) of the HTTPException a route raises."""
    with pytest.raises(HTTPException) as ei:
        srv.call(fn, token, **kw)
    return ei.value.status_code, ei.value.detail, getattr(ei.value, "code", None)


def _req(ip="9.9.9.9"):
    from conftest import HAVE_STACK
    from fastapi import Request
    if HAVE_STACK:
        return Request({"type": "http", "headers": [], "client": (ip, 1234)})
    return Request(headers={}, client_host=ip)


def test_every_api_error_uses_a_known_code():
    """Static scan: each ApiError(status, detail, "code") in api/ names a code in errors.CODES."""
    root = Path(__file__).resolve().parent.parent / "api"
    used = set()
    for py in root.rglob("*.py"):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "ApiError":
                assert len(node.args) >= 3 and isinstance(node.args[2], ast.Constant), \
                    f"{py.name}:{node.lineno} ApiError needs a literal code"
                used.add(node.args[2].value)
    assert used, "no ApiError found"
    assert used <= errors.CODES, used - errors.CODES
    for c in ("invalid_credentials", "email_taken", "invite_not_found", "id_mismatch",
              "profile_missing", "already_in_family", "rate_limited", "not_linked"):
        assert c in used, c


def test_api_error_is_an_http_exception_with_english_detail():
    e = errors.ApiError(404, "invite code not found", "invite_not_found")
    assert isinstance(e, HTTPException)
    assert e.body() == {"detail": "invite code not found", "code": "invite_not_found"}


def test_auth_codes(srv):
    register(srv, "dup@example.com", "guardian")
    body = RegisterRequest(email="DUP@example.com", password="password123", role="guardian",
                           first_name="A", last_name="B", id_number="000000000")
    assert err(srv, auth.register, body=body) == (409, "email already registered", "email_taken")
    bad_role = RegisterRequest(email="r@example.com", password="password123", role="admin",
                               first_name="A", last_name="B", id_number="000000000")
    assert err(srv, auth.register, body=bad_role)[2] == "invalid_role"
    for email, pw in (("dup@example.com", "wrong-password"), ("nobody@example.com", "password123")):
        assert err(srv, auth.login, body=LoginRequest(email=email, password=pw)) == \
            (401, "invalid credentials", "invalid_credentials")


def test_login_locked_code_and_retry_after(srv):
    register(srv, "lock@example.com", "child")
    for _ in range(10):
        err(srv, auth.login, body=LoginRequest(email="lock@example.com", password="nope-nope"))
    with pytest.raises(HTTPException) as ei:
        srv.call(auth.login, body=LoginRequest(email="lock@example.com", password="password123"))
    e = ei.value
    assert (e.status_code, e.code) == (429, "login_locked")
    assert e.detail == "too many failed logins for this account, try again later"
    assert 1 <= int(e.headers["Retry-After"]) <= 901


def test_rate_limited_code_and_retry_after(srv):
    dep = security.rate_limit("t-codes", 2, 60)
    dep(_req())
    dep(_req())
    with pytest.raises(HTTPException) as ei:
        dep(_req())
    e = ei.value
    assert (e.status_code, e.detail, e.code) == (429, "too many requests, slow down", "rate_limited")
    assert 1 <= int(e.headers["Retry-After"]) <= 61


def test_refresh_and_password_codes(srv):
    r = register(srv, "ref@example.com", "child")
    assert err(srv, auth.refresh, body=RefreshRequest(refresh_token="x" * 40))[2] == "invalid_refresh_token"
    srv.call(auth.refresh, body=RefreshRequest(refresh_token=r.refresh_token))
    old = srv.rows(RefreshToken, RefreshToken.token_hash == hash_token(r.refresh_token))[0]
    srv.set(RefreshToken, old.id, revoked_at=datetime.now(timezone.utc) - timedelta(minutes=5))
    assert err(srv, auth.refresh, body=RefreshRequest(refresh_token=r.refresh_token))[2] == "refresh_reused"

    r2 = register(srv, "ref2@example.com", "child")
    rt = srv.rows(RefreshToken, RefreshToken.token_hash == hash_token(r2.refresh_token))[0]
    srv.set(RefreshToken, rt.id, expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    assert err(srv, auth.refresh, body=RefreshRequest(refresh_token=r2.refresh_token))[2] == "session_expired"

    r3 = register(srv, "pw@example.com", "guardian")
    assert err(srv, auth.change_password, r3.access_token,
               body=PasswordChangeRequest(current_password="wrong-one", new_password="newpassword1"))[2] \
        == "wrong_password"
    assert err(srv, auth.change_password, r3.access_token,
               body=PasswordChangeRequest(current_password="password123", new_password="password123"))[2] \
        == "same_password"


def test_token_codes(srv):
    from api.dependencies import _device_user
    r = register(srv, "tok@example.com", "child")
    with srv.session() as db:
        with pytest.raises(HTTPException) as ei:
            srv.user("not-a-jwt", db)
        assert ei.value.code == "invalid_token" and ei.value.detail == "invalid or expired token"
    srv.call(auth.logout_all, r.access_token)
    with srv.session() as db:
        with pytest.raises(HTTPException) as ei:
            srv.user(r.access_token, db)
        assert ei.value.code == "session_revoked"
        with pytest.raises(HTTPException) as ei:
            _device_user("cbgd_" + "z" * 40, "monitor", db)
        assert (ei.value.status_code, ei.value.code) == (401, "device_revoked")


def test_family_join_codes(srv):
    g = register(srv, "jg@example.com", "guardian", "111111111")
    fam = srv.call(family.create_family, g.access_token)
    k = register(srv, "jk@example.com", "child", "222222222")
    join = family.join_family

    assert err(srv, join, g.access_token, body=FamilyJoinRequest(invite_code=fam.invite_code))[2] == "child_only"
    assert err(srv, join, k.access_token, body=FamilyJoinRequest(invite_code="ZZZZZZZZ")) == \
        (404, "invite code not found", "invite_not_found")
    s, d, c = err(srv, join, k.access_token, body=FamilyJoinRequest(invite_code=fam.invite_code))
    assert (s, c) == (403, "profile_missing") and "has to add your profile" in d
    srv.call(family.add_registered_child, g.access_token,
             body=RegisteredChildRequest(first_name="Kid", last_name="User", id_number="333333333"))
    s, d, c = err(srv, join, k.access_token, body=FamilyJoinRequest(invite_code=fam.invite_code))
    assert (s, c) == (403, "id_mismatch") and "does not match" in d

    f2 = family_with_child(srv, prefix="other", child_id="222222222")   # same ID: k could join f2
    s, d, c = err(srv, join, f2["k"], body=FamilyJoinRequest(invite_code=fam.invite_code))
    assert (s, c) == (409, "already_in_family") and "already linked to another family" in d
    assert err(srv, family.create_family, k.access_token)[2] == "guardian_only"


def test_child_link_codes(srv):
    k = register(srv, "lonely@example.com", "child", "444444444")
    assert err(srv, family.child_status, k.access_token) == (404, "not linked to any family", "not_linked")
    assert err(srv, alerts.test_alert, k.access_token)[::2] == (400, "not_linked")
    s, d, c = err(srv, alerts.monitor_batch, k.access_token, body=_batch())
    assert (s, c) == (400, "not_linked") and d.startswith("child is not linked")
    g = register(srv, "nofam@example.com", "guardian", "555555555")
    assert err(srv, family.list_members, g.access_token) == (404, "no family created yet", "no_family")
    assert err(srv, family.child_status, g.access_token)[2] == "child_only"


def _batch():
    from api.schemas import MonitorBatchRequest
    return MonitorBatchRequest(items=[{"client_id": "1", "text": "hi", "source_app": "WhatsApp"}])


def test_family_admin_and_checkin_codes(srv):
    f = family_with_child(srv)
    other = register(srv, "co@example.com", "guardian", "666666666")
    assert err(srv, family_admin.join_as_guardian, other.access_token,
               body=GuardianJoinRequest(code="NOPE123456"))[2] == "invite_not_found"
    assert err(srv, family.remove_child, f["g"], child_id="nobody")[2] == "child_not_in_family"
    assert err(srv, checkins.templates, f["k"])[2] == "guardian_only"
    for _ in range(checkins.MAX_CHECKINS_PER_DAY):
        srv.call(checkins.send_checkin, f["g"], body=CheckInCreate(child_id=f["k_id"], message="hi"))
    s, d, c = err(srv, checkins.send_checkin, f["g"], body=CheckInCreate(child_id=f["k_id"], message="hi"))
    assert (s, c) == (429, "checkin_daily_limit") and "per child per day" in d
    assert err(srv, alerts.get_alert, f["g"], alert_id="nope")[2] == "not_found"
    s, d, c = err(srv, family_admin.update_settings, f["g"], body={"push_mode": "loud"})
    assert (s, c) == (422, "invalid_settings")


def test_http_body_has_code_next_to_unchanged_detail(client):
    """End to end: the exception handler puts `code` in the JSON; plain errors have none."""
    from conftest import register as http_register
    http_register(client, "h@example.com", "guardian", "111111111")
    r = client.post("/auth/login", json={"email": "h@example.com", "password": "wrong-password"})
    assert r.status_code == 401
    assert r.json() == {"detail": "invalid credentials", "code": "invalid_credentials"}
    r = client.post("/auth/register", json={"email": "h@example.com", "password": "password123",
                                            "role": "guardian", "first_name": "A", "last_name": "B",
                                            "id_number": "000000000"})
    assert r.status_code == 409 and r.json()["code"] == "email_taken"
    assert r.json()["detail"] == "email already registered"
    k = http_register(client, "hk@example.com", "child", "222222222")
    r = client.post("/family/join", headers=k, json={"invite_code": "ZZZZZZZZ"})
    assert r.status_code == 404 and r.json() == {"detail": "invite code not found", "code": "invite_not_found"}
    r = client.get("/family/child-status", headers=k)
    assert r.status_code == 404 and r.json()["code"] == "not_linked"
    for _ in range(12):
        r = client.post("/family/join", headers=k, json={"invite_code": "ZZZZZZZZ"})
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) >= 1
    r = client.get("/auth/sessions", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401 and r.json()["code"] == "invalid_token"
