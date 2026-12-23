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


# ── 3. weekly family summary push ────────────────────────────────────────────

from api import jobs, policy  # noqa: E402
from api.models import Family, User  # noqa: E402

UTC = timezone.utc
SUN_19_JLM = datetime(2026, 12, 20, 17, 0, tzinfo=UTC)     # Sunday 19:00 in Asia/Jerusalem (UTC+2)


def _weekly(**over):
    s = policy.normalize_settings({"weekly_summary": True, "weekly_day": 6, "digest_hour": 19,
                                   "timezone": "Asia/Jerusalem"})
    s.update(over)
    return s


def test_weekly_settings_default_off_and_validated():
    d = policy.default_settings()
    assert d["weekly_summary"] is False and d["weekly_day"] == 6
    s = policy.normalize_settings({"weekly_summary": True, "weekly_day": 3})
    assert s["weekly_summary"] is True and s["weekly_day"] == 3
    for bad in (7, -1, True, "3", 2.5):
        with pytest.raises(policy.SettingsError):
            policy.normalize_settings({"weekly_day": bad})
    # stored junk falls back instead of breaking the jobs
    assert policy.normalize_settings({}, base={"weekly_day": 99})["weekly_day"] == 6


@pytest.mark.parametrize("tz_kw", [{"timezone": "Asia/Jerusalem"},
                                   {"timezone": None, "utc_offset_minutes": 120}])
def test_weekly_due_at_the_weekly_moment(tz_kw):
    s = _weekly(**tz_kw)
    assert not policy.weekly_due(SUN_19_JLM - timedelta(minutes=1), s, None)       # Sunday 18:59 local
    assert policy.weekly_due(SUN_19_JLM, s, None)
    assert policy.weekly_due(SUN_19_JLM + timedelta(hours=35), s, None)            # within the grace
    assert not policy.weekly_due(SUN_19_JLM + timedelta(hours=36, minutes=1), s, None)
    assert not policy.weekly_due(SUN_19_JLM + timedelta(hours=1), s, SUN_19_JLM)    # once a week
    assert policy.weekly_due(SUN_19_JLM + timedelta(days=7), s, SUN_19_JLM)        # next week
    assert not policy.weekly_due(SUN_19_JLM, {**s, "weekly_summary": False}, None)  # opt-in
    assert policy.weekly_due(SUN_19_JLM + timedelta(days=4), {**s, "weekly_day": 3}, None)  # Thursday


def test_weekly_waits_for_quiet_hours_to_end():
    s = _weekly(quiet_hours={"enabled": True, "start": "18:00", "end": "20:00"})
    assert not policy.weekly_due(SUN_19_JLM + timedelta(minutes=30), s, None)       # 19:30 local
    assert policy.weekly_due(SUN_19_JLM + timedelta(hours=1), s, None)              # 20:00 local


def _enable_weekly(srv, f, now, **extra):
    """weekly on today's weekday (UTC) at 00:00 UTC, so the summary is due `now`."""
    body = {"weekly_summary": True, "weekly_day": now.weekday(), "digest_hour": 0,
            "timezone": None, "utc_offset_minutes": 0, **extra}
    return srv.call(family_admin.update_settings, f["g"], body=body)


def _weekly_pushes(srv):
    return [(p, d) for p, d in zip(srv.pushes, srv.push_data) if d == {"type": "weekly"}]


def test_weekly_push_counts_and_ids_only_data(srv):
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult", severity=2))
    monitor(srv, f["k"], "first nasty text")
    srv.classify_with(lambda text: verdict("threat", severity=3))
    monitor(srv, f["k"], "second nasty text", sender="b")
    srv.classify_with(lambda text: verdict("insult", severity=2))
    monitor(srv, f["k"], "third", sender="c")
    monitor(srv, f["k"], "fourth", sender="d")
    monitor(srv, f["k"], "fifth", sender="e")
    rows = sorted(srv.rows(Alert), key=lambda a: a.message_text)
    by_text = {a.message_text: a for a in rows}
    srv.set(Alert, by_text["third"].id, status="false_positive")
    srv.set(Alert, by_text["fourth"].id, is_test=True)
    srv.set(Alert, by_text["fifth"].id, timestamp=utcnow() - timedelta(days=8))
    now = utcnow() + timedelta(seconds=5)
    _enable_weekly(srv, f, now)
    srv.pushes.clear()
    srv.push_data.clear()

    assert srv.run(jobs.send_weekly_summaries, now) == 1
    (tok, title, body), data = _weekly_pushes(srv)[0]
    assert tok == "guardian-device" and title == "Weekly summary"
    assert body == "This week: 2 alerts (1 high risk) — tap for the summary"
    assert data == {"type": "weekly"}
    assert "nasty" not in title + body and "Kid" not in body
    # once a week
    assert srv.run(jobs.send_weekly_summaries, now + timedelta(hours=2)) == 0
    assert srv.rows(Family)[0].last_weekly_at is not None


def test_weekly_off_by_default_and_opt_out(srv):
    f = family_with_child(srv)
    now = utcnow() + timedelta(seconds=5)
    srv.call(family_admin.update_settings, f["g"], body={"digest_hour": 0, "timezone": None,
                                                         "utc_offset_minutes": 0})
    assert srv.run(jobs.send_weekly_summaries, now) == 0
    _enable_weekly(srv, f, now)
    srv.call(family_admin.update_settings, f["g"], body={"weekly_summary": False})
    assert srv.run(jobs.send_weekly_summaries, now) == 0
    assert _weekly_pushes(srv) == []


def test_weekly_quiet_week_and_quiet_hours(srv):
    f = family_with_child(srv)
    now = utcnow() + timedelta(seconds=5)
    hh = lambda d: d.strftime("%H:%M")  # noqa: E731
    _enable_weekly(srv, f, now, quiet_hours={"enabled": True, "start": hh(now - timedelta(minutes=30)),
                                             "end": hh(now + timedelta(minutes=30))})
    assert srv.run(jobs.send_weekly_summaries, now) == 0                       # held by quiet hours
    later = now + timedelta(minutes=31)
    assert srv.run(jobs.send_weekly_summaries, later) == 1                     # sent after them
    (_, title, body), _ = _weekly_pushes(srv)[0]
    assert body == "This week: no alerts — tap for the summary"


def test_weekly_push_in_each_guardians_language(srv):
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult", severity=2))
    monitor(srv, f["k"], "x")
    srv.set(User, f["g_id"], language="he")
    now = utcnow() + timedelta(seconds=5)
    _enable_weekly(srv, f, now)
    assert srv.run(jobs.send_weekly_summaries, now) == 1
    (_, title, body), _ = _weekly_pushes(srv)[0]
    assert title == "סיכום שבועי"
    assert body == "השבוע: התראה אחת — אפשר להקיש לסיכום"


def test_weekly_push_text_variants():
    assert jobs.weekly_push_text("en", 0, 0)[1] == "This week: no alerts — tap for the summary"
    assert jobs.weekly_push_text("en", 1, 0)[1] == "This week: 1 alert — tap for the summary"
    assert jobs.weekly_push_text("en", 1, 1)[1] == "This week: 1 alert (high risk) — tap for the summary"
    assert jobs.weekly_push_text("en", 5, 0)[1] == "This week: 5 alerts — tap for the summary"
    assert jobs.weekly_push_text("he", 5, 2) == ("סיכום שבועי", "השבוע: 5 התראות (2 בסיכון גבוה) — אפשר להקיש לסיכום")


def test_weekly_in_settings_get_put(srv):
    f = family_with_child(srv)
    out = srv.call(family_admin.get_settings, f["g"])
    assert out["settings"]["weekly_summary"] is False and out["settings"]["weekly_day"] == 6
    srv.call(family_admin.update_settings, f["g"], body={"weekly_summary": True, "weekly_day": 4})
    s = srv.call(family_admin.get_settings, f["g"])["settings"]
    assert s["weekly_summary"] is True and s["weekly_day"] == 4
    assert err(srv, family_admin.update_settings, f["g"], body={"weekly_day": 9})[::2] == (422, "invalid_settings")


def test_weekly_column_in_startup_migration():
    from api.main import _NEW_COLUMNS
    assert ("last_weekly_at", "DATETIME") in _NEW_COLUMNS["families"]


def test_weekly_job_runs_from_run_jobs_once(srv, monkeypatch):
    called = []
    monkeypatch.setattr(jobs, "send_weekly_summaries", lambda db, now=None: called.append(1) or 0)
    jobs.run_jobs_once()
    assert called == [1]


# ── 4. security / robustness pass ────────────────────────────────────────────

import asyncio  # noqa: E402

import api.classifier  # noqa: E402
from api import bodylimit  # noqa: E402
from api.models import CheckIn, DeviceToken, RegisteredChild  # noqa: E402
from api.routers import classify, devices, reports  # noqa: E402
from api.schemas import (AlertCreateRequest, CheckInReply, ClassifyRequest, HelpSignal,  # noqa: E402
                         MonitorRequest)


def test_model_errors_do_not_leak_server_details(srv):
    f = family_with_child(srv)

    def missing(text):
        raise api.classifier.ModelUnavailable("No model: put the model in /var/data/models/secret-dir")

    def broken(text):
        raise RuntimeError("tensor shape mismatch at /app/api/predictor.py")
    srv.classify_with(missing)
    for s, d, c in (err(srv, alerts.monitor, f["k"], body=MonitorRequest(text="hi")),
                    err(srv, classify.classify_text, body=ClassifyRequest(text="hi"))):
        assert (s, c) == (503, "model_unavailable")
        assert "/" not in d and "secret" not in d
    srv.classify_with(broken)
    assert err(srv, classify.classify_text, body=ClassifyRequest(text="hi")) == (500, "Model error", "model_error")


def test_old_alert_route_bounds_source_app(srv):
    from pydantic import ValidationError
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult"))
    with pytest.raises(ValidationError):
        AlertCreateRequest(message_text="x", source_app="A" * 201)
    srv.call(alerts.create_alert, f["k"], body=AlertCreateRequest(message_text="x", source_app="  " + "B" * 150))
    assert srv.rows(Alert)[0].source_app == "B" * 60


def test_child_checkins_are_scoped_to_the_current_family(srv):
    a = family_with_child(srv, "a", child_id="123456789")
    old = srv.call(checkins.send_checkin, a["g"], body=CheckInCreate(child_id=a["k_id"], message="from A"))["id"]
    srv.call(checkins.help_signal, a["k"], body=HelpSignal(kind="ok"))
    srv.call(family.remove_child, a["g"], child_id=a["k_id"])
    # the same child joins family B
    gb = register(srv, "b-guardian@example.com", "guardian", "222222222")
    fb = srv.call(family.create_family, gb.access_token)
    srv.call(family.add_registered_child, gb.access_token,
             body=RegisteredChildRequest(first_name="Kid", last_name="User", id_number="123456789"))
    srv.call(family.join_family, a["k"], body=FamilyJoinRequest(invite_code=fb.invite_code))
    assert srv.call(checkins.pending, a["k"]) == []
    assert srv.call(checkins.my_signals, a["k"]) == []
    assert err(srv, checkins.reply, a["k"], checkin_id=old, body=CheckInReply(response="help"))[::2] == \
        (404, "not_found")
    assert srv.rows(CheckIn, CheckIn.id == old)[0].response is None


def test_registered_children_capped_per_family(srv, monkeypatch):
    monkeypatch.setattr(family, "MAX_REGISTERED_CHILDREN", 2)
    g = register(srv, "cap@example.com", "guardian", "111111111")
    srv.call(family.create_family, g.access_token)
    for idn in ("100000001", "100000002"):
        srv.call(family.add_registered_child, g.access_token,
                 body=RegisteredChildRequest(first_name="K", last_name="U", id_number=idn))
    s, d, c = err(srv, family.add_registered_child, g.access_token,
                  body=RegisteredChildRequest(first_name="K", last_name="U", id_number="100000003"))
    assert (s, c) == (409, "too_many_children")
    assert srv.count(RegisteredChild) == 2


def test_guardian_cannot_use_child_routes_and_vice_versa(srv):
    f = family_with_child(srv)
    for fn, kw in [(checkins.pending, {}), (checkins.my_signals, {}), (family.child_status, {}),
                   (family_admin.child_config, {}), (checkins.help_signal, {"body": HelpSignal(kind="help")}),
                   (alerts.monitor, {"body": MonitorRequest(text="x")}), (alerts.test_alert, {}),
                   (devices.register_device, {"body": devices.DeviceRegister()})]:
        assert err(srv, fn, f["g"], **kw)[0] == 403, fn.__name__
    for fn in (family_admin.list_guardians, family_admin.rotate_invite, family_admin.invite_guardian,
               devices.list_devices, reports.insights, checkins.list_checkins):
        assert err(srv, fn, f["k"])[::2] == (403, "guardian_only"), fn.__name__
    assert srv.call(family.list_registered_children, f["g"])          # guardian: fine
    assert err(srv, family.list_registered_children, f["k"])[2] == "guardian_only"


def test_other_family_cannot_open_alert_coach_insights_or_devices(srv):
    a = family_with_child(srv, "a", child_id="123456789", fcm="a-device")
    b = family_with_child(srv, "b", child_id="987654321", fcm="b-device")
    srv.classify_with(lambda text: verdict("insult"))
    alert_id = monitor(srv, a["k"], "family A text")["alert_id"]
    for fn in (alerts.get_alert, alerts.coach, alerts.explain):
        assert err(srv, fn, b["g"], alert_id=alert_id)[::2] == (404, "not_found"), fn.__name__
    assert err(srv, reports.insights, b["g"], child_id=a["k_id"])[0] == 404
    dev = srv.call(devices.register_device, a["k"], body=devices.DeviceRegister(name="Pixel"))
    assert err(srv, devices.revoke_device, b["g"], device_id=dev["device_id"])[0] == 404
    assert srv.rows(DeviceToken, DeviceToken.id == dev["device_id"])[0].revoked_at is None
    assert srv.call(devices.list_devices, b["g"]) == []


def _asgi(mw, headers, chunks):
    """Run the middleware once. Returns (sent messages, what the app received)."""
    sent, got = [], []

    async def app(scope, receive, send):
        while True:
            msg = await receive()
            got.append(msg)
            if msg["type"] == "http.disconnect" or not msg.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})
    queue = [{"type": "http.request", "body": c, "more_body": i < len(chunks) - 1} for i, c in enumerate(chunks)]

    async def receive():
        return queue.pop(0)

    async def send(msg):
        sent.append(msg)
    asyncio.run(bodylimit.BodySizeLimit(app, max_bytes=mw)(
        {"type": "http", "headers": headers}, receive, send))
    return sent, got


def test_body_limit_rejects_large_content_length():
    sent, got = _asgi(100, [(b"content-length", b"101")], [b"x" * 101])
    assert sent[0]["status"] == 413 and got == []
    import json as _json
    assert _json.loads(sent[1]["body"]) == {"detail": "request body too large", "code": "payload_too_large"}


def test_body_limit_lets_normal_bodies_through_and_cuts_chunked_floods():
    sent, got = _asgi(100, [(b"content-length", b"100")], [b"x" * 100])
    assert sent[0]["status"] == 200 and got[0]["body"] == b"x" * 100
    sent, got = _asgi(100, [], [b"x" * 60, b"x" * 60])          # chunked, no length
    assert got[-1] == {"type": "http.disconnect"}
    assert bodylimit.MAX_BODY_BYTES >= 600_000                  # a full monitor batch still fits


def test_body_limit_is_installed(client):
    from conftest import HAVE_STACK
    from api.main import app
    if not HAVE_STACK:
        assert any(cls is bodylimit.BodySizeLimit for cls, _ in app.middleware)
        return
    r = client.post("/auth/login", content=b"{" + b" " * (bodylimit.MAX_BODY_BYTES + 10) + b"}",
                    headers={"content-type": "application/json"})
    assert r.status_code == 413 and r.json()["code"] == "payload_too_large"


# ── 5. indexes for the hot queries ───────────────────────────────────────────

import sqlite3  # noqa: E402

from api import main as api_main  # noqa: E402

HOT = {"ix_alerts_family_ts", "ix_alerts_child_ts", "ix_checkins_family_created",
       "ix_checkins_child_created", "ix_device_tokens_child_id"}


def _old_db():
    """A database as an older server left it: the tables, the single-column indexes, none of the new ones."""
    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE alerts (id VARCHAR PRIMARY KEY, family_id VARCHAR, child_id VARCHAR, timestamp DATETIME,
                             severity INTEGER);
        CREATE INDEX ix_alerts_family_id ON alerts (family_id);
        CREATE INDEX ix_alerts_timestamp ON alerts (timestamp);
        CREATE TABLE checkins (id VARCHAR PRIMARY KEY, family_id VARCHAR, child_id VARCHAR, created_at DATETIME);
        CREATE TABLE device_tokens (id VARCHAR PRIMARY KEY, child_id VARCHAR, family_id VARCHAR);
        CREATE TABLE family_members (id VARCHAR PRIMARY KEY, family_id VARCHAR, child_id VARCHAR);
    """)
    return con


def _tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _indexes(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}


def test_index_migration_is_idempotent_and_adds_the_hot_indexes():
    con = _old_db()
    tables = _tables(con)
    for _ in range(3):                     # every restart runs it again
        for stmt in api_main.index_statements(lambda t: t in tables):
            con.execute(stmt)
    assert HOT <= _indexes(con)
    cols = {r[2] for r in con.execute("PRAGMA index_info(ix_alerts_family_ts)")}
    assert cols == {"family_id", "timestamp"}


def test_index_migration_skips_missing_tables():
    stmts = api_main.index_statements(lambda t: t == "alerts")
    assert stmts and all(" ON alerts " in s for s in stmts)


def test_hot_queries_use_the_new_indexes():
    con = _old_db()
    tables = _tables(con)
    for stmt in api_main.index_statements(lambda t: t in tables):
        con.execute(stmt)
    plan = " ".join(str(r) for r in con.execute(
        "EXPLAIN QUERY PLAN SELECT * FROM alerts WHERE family_id = ? AND timestamp >= ? AND timestamp < ?",
        ("f", "2026-01-01", "2026-02-01")))
    assert "ix_alerts_family_ts" in plan, plan
    plan = " ".join(str(r) for r in con.execute(
        "EXPLAIN QUERY PLAN SELECT * FROM checkins WHERE family_id = ? AND created_at >= ?", ("f", "2026-01-01")))
    assert "ix_checkins_family_created" in plan, plan


def test_startup_migration_twice_on_the_real_database():
    """Real SQLAlchemy only (the fake has no SQL engine): _migrate_db() on the live test DB
    twice, then the indexes are there."""
    from conftest import HAVE_STACK
    if not HAVE_STACK:
        assert all(len(x) == 3 for x in api_main._NEW_INDEXES)
        return
    from sqlalchemy import inspect as sa_inspect
    from api.database import Base, engine
    Base.metadata.create_all(bind=engine)
    api_main._migrate_db()
    api_main._migrate_db()
    names = {ix["name"] for t in ("alerts", "checkins", "device_tokens")
             for ix in sa_inspect(engine).get_indexes(t)}
    assert HOT <= names


# ── 6. bugs found on the way ─────────────────────────────────────────────────

from api.schemas import FCMTokenUpdate  # noqa: E402


def test_push_token_belongs_to_the_last_account_that_registered_it(srv):
    """A phone handed from the guardian to the child: the guardian's alert pushes must stop
    going to it once the child's account registers the same FCM token."""
    f = family_with_child(srv, fcm="shared-phone")
    srv.call(auth.update_fcm_token, f["k"], body=FCMTokenUpdate(fcm_token="shared-phone"))
    users = {u.id: u.fcm_token for u in srv.rows(User)}
    assert users[f["k_id"]] == "shared-phone" and users[f["g_id"]] is None
    srv.classify_with(lambda text: verdict("threat", severity=3))
    srv.pushes.clear()
    monitor(srv, f["k"], "x")
    assert [p for p in srv.pushes if p[0] == "shared-phone"] == []
    # registering your own token again changes nothing for anyone else
    srv.call(auth.update_fcm_token, f["g"], body=FCMTokenUpdate(fcm_token="new-guardian-phone"))
    srv.call(auth.update_fcm_token, f["g"], body=FCMTokenUpdate(fcm_token="new-guardian-phone"))
    assert {u.id: u.fcm_token for u in srv.rows(User)}[f["k_id"]] == "shared-phone"


def test_in_app_digest_leaves_out_false_alarms_like_the_push(srv):
    from api.schemas import AlertStatusUpdate
    f = family_with_child(srv)
    srv.classify_with(lambda text: verdict("insult"))
    a1 = monitor(srv, f["k"], "x")["alert_id"]
    monitor(srv, f["k"], "y", sender="s")
    srv.call(alerts.set_status, f["g"], alert_id=a1, body=AlertStatusUpdate(status="false_positive"))
    d = srv.call(alerts.get_digest, f["g"])
    assert d["total"] == 1 and d["title"] == "Daily summary: 1 alert"


def test_correct_login_clears_old_failed_attempts(srv):
    register(srv, "typo@example.com", "guardian")
    for _round in range(2):
        for _ in range(9):
            err(srv, auth.login, body=LoginRequest(email="typo@example.com", password="typo-typo"))
        assert srv.call(auth.login, body=LoginRequest(email="typo@example.com", password="password123")).access_token
    for _ in range(10):                    # the lock itself still works
        err(srv, auth.login, body=LoginRequest(email="typo@example.com", password="typo-typo"))
    assert err(srv, auth.login, body=LoginRequest(email="typo@example.com", password="password123"))[2] == "login_locked"


def test_checkin_and_help_pushes_carry_ids_only_data(srv, monkeypatch):
    import api.routers.checkins as checkins_mod
    from api.schemas import HelpSignal
    got = []
    monkeypatch.setattr(checkins_mod, "send_push",
                        lambda tok, title, body, data=None: got.append((tok, title, body, data)))
    f = family_with_child(srv)
    srv.call(auth.update_fcm_token, f["k"], body=FCMTokenUpdate(fcm_token="kid-phone"))
    c = srv.call(checkins.send_checkin, f["g"], body=CheckInCreate(child_id=f["k_id"], message="private words"))
    assert got[-1][0] == "kid-phone" and got[-1][3] == {"type": "checkin", "checkin_id": c["id"]}
    srv.call(checkins.reply, f["k"], checkin_id=c["id"], body=CheckInReply(response="talk", note="secret note"))
    assert got[-1][0] == "guardian-device"
    assert got[-1][3] == {"type": "checkin_reply", "checkin_id": c["id"], "child_id": f["k_id"]}
    h = srv.call(checkins.help_signal, f["k"], body=HelpSignal(kind="help", note="another secret"))
    assert got[-1][3] == {"type": "help", "checkin_id": h["id"], "child_id": f["k_id"]}
    for tok, title, body, data in got:
        assert not any(w in f"{title} {body} {data}" for w in ("private", "secret"))


def test_fcm_send_push_reports_dead_tokens(monkeypatch):
    import sys
    import types
    from api import fcm

    class UnregisteredError(Exception):
        pass

    class Boom(Exception):
        pass
    sent = []
    messaging = types.SimpleNamespace(
        UnregisteredError=UnregisteredError, SenderIdMismatchError=None,
        AndroidConfig=lambda **kw: kw, AndroidNotification=lambda **kw: kw,
        Notification=lambda **kw: kw, Message=lambda **kw: kw, send=lambda msg: sent.append(msg))
    pkg = types.ModuleType("firebase_admin")
    pkg.messaging = messaging
    monkeypatch.setitem(sys.modules, "firebase_admin", pkg)
    monkeypatch.setitem(sys.modules, "firebase_admin.messaging", messaging)
    monkeypatch.setattr(fcm, "_get_app", lambda: object())
    assert fcm.send_push("tok", "t", "b", data={"type": "weekly"}) == fcm.SENT
    assert sent[0]["data"] == {"type": "weekly"}

    def dead(msg):
        raise UnregisteredError("gone")
    monkeypatch.setattr(messaging, "send", dead)
    assert fcm.send_push("tok", "t", "b") == fcm.UNREGISTERED

    def other(msg):
        raise Boom("quota")
    monkeypatch.setattr(messaging, "send", other)
    assert fcm.send_push("tok", "t", "b") == fcm.FAILED
    monkeypatch.setattr(fcm, "_get_app", lambda: None)
    assert fcm.send_push("tok", "t", "b") == fcm.DISABLED


def test_dead_guardian_token_is_dropped_and_not_counted(srv, monkeypatch):
    import api.routers.alerts as alerts_mod
    import api.routers.checkins as checkins_mod
    from api.schemas import HelpSignal
    f = family_with_child(srv, fcm="dead-phone")
    srv.call(auth.update_fcm_token, f["g"], body=FCMTokenUpdate(fcm_token="dead-phone"))
    calls = []

    def fake(tok, title, body, data=None):
        calls.append(tok)
        return "unregistered" if tok == "dead-phone" else "sent"
    monkeypatch.setattr(checkins_mod, "send_push", fake)
    monkeypatch.setattr(alerts_mod, "send_push", fake)
    out = srv.call(checkins.help_signal, f["k"], body=HelpSignal(kind="help"))
    assert out["notified_guardians"] == 0          # the child app then says "call your guardian"
    assert {u.id: u.fcm_token for u in srv.rows(User)}[f["g_id"]] is None
    srv.classify_with(lambda text: verdict("threat", severity=3))
    monitor(srv, f["k"], "x")
    assert calls == ["dead-phone"]                 # never tried again
    assert srv.rows(Alert)[0].pushed is False


def test_export_includes_the_stored_push_language(srv):
    from api.routers import account
    r = register(srv, "lang@example.com", "guardian")
    assert srv.call(account.export_data, r.access_token)["account"]["language"] == "en"
    srv.call(auth.update_fcm_token, r.access_token, body=FCMTokenUpdate(fcm_token="p", language="he-IL"))
    out = srv.call(account.export_data, r.access_token)["account"]
    assert out["language"] == "he" and out["push_notifications"] is True
