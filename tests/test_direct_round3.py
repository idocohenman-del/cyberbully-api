"""Round 3: child device tokens, heartbeat/protection health, batch monitor, /alerts/help,
catch-up and health pushes, coach and insights. Direct calls (tests/directlib.py)."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from api import jobs
from api.crypto_util import hash_token
from api.models import Alert, DeviceToken, Family
from api.routers import account, alerts, auth, checkins, devices, family, family_admin, reports
from api.schemas import (AlertHelpRequest, FamilyJoinRequest, HelpSignal, MonitorBatchRequest,
                         MonitorRequest, PasswordChangeRequest, RegisteredChildRequest)
from directlib import family_with_child, monitor, register, verdict

NOW = lambda: datetime.now(timezone.utc)   # noqa: E731
INSULT = lambda t: verdict("insult", severity=2)   # noqa: E731
THREAT = lambda t: verdict("threat", severity=3)   # noqa: E731


def _pair(srv, a, name="Pixel 7", replaces=None):
    return srv.call(devices.register_device, a["k"], body=devices.DeviceRegister(name=name, replaces=replaces))


def _batch(srv, tok, items):
    return srv.call(alerts.monitor_batch, tok, body=MonitorBatchRequest(items=items))


def _hb(srv, tok, **kw):
    body = {"notification_access": True, "listener_connected": True, "battery_optimization_exempt": True,
            "queued": 0, **kw}
    return srv.call(devices.heartbeat, tok, body=devices.HeartbeatRequest(**body))


# ── device tokens ────────────────────────────────────────────────────────────

def test_device_token_is_scoped_hashed_and_works_for_phone_routes(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    tok = d["device_token"]
    assert tok.startswith("cbgd_") and [x.token_hash for x in srv.rows(DeviceToken)] == [hash_token(tok)]
    assert tok not in srv.all_stored_values()
    srv.classify_with(INSULT)
    assert monitor(srv, tok, "x")["flagged"]
    assert _hb(srv, tok)["protection"] == "on"
    assert srv.call(family_admin.child_config, tok)["help_button"] is True
    assert srv.call(checkins.help_signal, tok, body=HelpSignal(kind="ok"))["status"] == "sent"
    # ...and nothing else: guardian or account routes use get_current_user (JWT only)
    for fn in (alerts.get_alerts, auth.list_sessions, account.export_data, checkins.pending,
               family.child_status):
        assert srv.fail(fn, tok)[0] == 401, fn.__name__
    # a device token cannot mint more device tokens
    assert srv.fail(devices.register_device, tok, body=devices.DeviceRegister(name="x"))[0] == 401


def test_device_token_without_scope_is_403(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    srv.set(DeviceToken, d["device_id"], scopes="heartbeat")
    assert srv.fail(alerts.monitor, d["device_token"], body=MonitorRequest(text="x"))[0] == 403


def test_device_token_outlives_access_token_but_not_revocation(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    srv.call(auth.logout_all, a["k"])                        # child's "sign out everywhere"
    assert srv.fail(alerts.monitor, d["device_token"], body=MonitorRequest(text="x"))[0] == 401
    d2 = _pair(srv, {"k": register_login(srv, "a-child@example.com")})
    srv.call(devices.revoke_device, a["g"], device_id=d2["device_id"])
    assert srv.fail(alerts.monitor, d2["device_token"], body=MonitorRequest(text="x"))[0] == 401


def register_login(srv, email):
    from directlib import login
    return login(srv, email).access_token


def test_removing_child_revokes_phone_and_new_family_rejects_old_token(srv):
    a = family_with_child(srv, "a", child_id="123456789")
    d = _pair(srv, a)
    srv.call(family.remove_child, a["g"], child_id=a["k_id"])
    assert srv.fail(alerts.monitor, d["device_token"], body=MonitorRequest(text="x"))[0] == 401
    assert srv.rows(DeviceToken)[0].revoked_by == "guardian"


def test_device_from_old_family_stops_after_move(srv):
    a = family_with_child(srv, "a", child_id="123456789")
    d = _pair(srv, a)
    srv.set(DeviceToken, d["device_id"], family_id="some-other-family")
    assert srv.fail(alerts.monitor, d["device_token"], body=MonitorRequest(text="x"))[0] == 401


def test_max_three_phones_and_replaces(srv):
    a = family_with_child(srv)
    first = _pair(srv, a, "p1")
    again = _pair(srv, a, "p1-new", replaces=first["device_id"])
    assert srv.fail(alerts.monitor, first["device_token"], body=MonitorRequest(text="x"))[0] == 401
    for i in range(3):
        _pair(srv, a, f"p{i + 2}")
    active = [x for x in srv.rows(DeviceToken) if x.revoked_at is None]
    assert len(active) == 3 and again["device_id"] not in {x.id for x in active}


def test_unpair_self_needs_device_token(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    assert srv.fail(devices.unpair_self, a["k"])[0] == 400
    assert srv.call(devices.unpair_self, d["device_token"])["status"] == "revoked"
    assert srv.fail(devices.heartbeat, d["device_token"], body=devices.HeartbeatRequest())[0] == 401


def test_guardian_device_routes_scoped_to_family(srv):
    a = family_with_child(srv, "a", child_id="123456789")
    b = family_with_child(srv, "b", child_id="987654321")
    d = _pair(srv, a)
    assert srv.call(devices.list_devices, b["g"]) == []
    assert srv.fail(devices.revoke_device, b["g"], device_id=d["device_id"])[0] == 404
    listed = srv.call(devices.list_devices, a["g"])
    assert listed[0]["name"] == "Pixel 7" and "token" not in json.dumps(listed).replace("paired", "")


@pytest.mark.xfail(strict=True, reason="BUG-DEV-1 (low): changing the child's password does not revoke "
                   "the phone's device token (logout-all does). Fix: call revoke_child_devices() in "
                   "auth.change_password for child accounts, or document it.")
def test_password_change_revokes_device_tokens(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    srv.call(auth.change_password, a["k"],
             body=PasswordChangeRequest(current_password="password123", new_password="newpassword1"))
    assert srv.fail(alerts.monitor, d["device_token"], body=MonitorRequest(text="x"))[0] == 401


# ── heartbeat / protection health ───────────────────────────────────────────

def test_heartbeat_old_app_status_row_then_pairing_replaces_it(srv):
    a = family_with_child(srv)
    out = _hb(srv, a["k"], battery_optimization_exempt=False)
    assert out["protection"] == "attention" and out["config"]["monitored_apps"] == []
    assert srv.rows(DeviceToken)[0].token_hash is None
    members = srv.call(family.list_members, a["g"])["children"][0]
    assert members["protection"] == "attention" and members["protection_on"] is True
    _pair(srv, a)
    active = [x for x in srv.rows(DeviceToken) if x.revoked_at is None]
    assert len(active) == 1 and active[0].token_hash is not None


def test_members_show_unknown_then_off(srv):
    a = family_with_child(srv)
    assert srv.call(family.list_members, a["g"])["children"][0]["protection"] == "unknown"
    d = _pair(srv, a)
    _hb(srv, d["device_token"], notification_access=False)
    ch = srv.call(family.list_members, a["g"])["children"][0]
    assert ch["protection"] == "off" and ch["protection_on"] is False and ch["devices"] == 1


def test_health_push_once_per_problem(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    _hb(srv, d["device_token"], notification_access=False)
    srv.pushes.clear()
    assert srv.run(jobs.send_health_alerts) == 1
    assert srv.run(jobs.send_health_alerts) == 0           # same problem: no second push
    tok, title, body = srv.pushes[0]
    assert tok == "guardian-device" and "Notification access" in body
    _hb(srv, d["device_token"])                            # fixed
    _hb(srv, d["device_token"], notification_access=False)  # broken again -> pushes again
    assert srv.run(jobs.send_health_alerts) == 1


def test_silent_phone_pushes_after_a_day_only(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    _hb(srv, d["device_token"])
    srv.set(DeviceToken, d["device_id"], last_heartbeat_at=NOW() - timedelta(hours=20))
    assert srv.run(jobs.send_health_alerts) == 0
    srv.set(DeviceToken, d["device_id"], last_heartbeat_at=NOW() - timedelta(hours=27))
    assert srv.run(jobs.send_health_alerts) == 1


# ── batch monitor ────────────────────────────────────────────────────────────

def test_batch_stores_only_flagged_and_dedupes_resends(srv):
    a = family_with_child(srv)
    alerts._seen.clear()
    srv.classify_with(lambda t: INSULT(t) if "bad" in t else {"prob_bully": 0.01, "categories": {},
                                                               "flagged": [], "severity": 0})
    items = [{"client_id": "c1", "text": "bad one", "source_app": "WhatsApp"},
             {"client_id": "c2", "text": "BATCH-SAFE-SECRET", "source_app": "WhatsApp"}]
    r = _batch(srv, a["k"], items)
    assert [x["flagged"] for x in r["results"]] == [True, False] and r["incomplete"] is False
    r2 = _batch(srv, a["k"], items)
    assert all(x.get("duplicate") for x in r2["results"]) and srv.count(Alert) == 1
    assert not any("BATCH-SAFE-SECRET" in v for v in srv.all_stored_values())


def test_batch_posted_at_becomes_alert_time_and_is_clamped(srv):
    a = family_with_child(srv)
    alerts._seen.clear()
    srv.classify_with(INSULT)
    two_h = (NOW() - timedelta(hours=2)).isoformat()
    future = (NOW() + timedelta(days=2)).isoformat()
    _batch(srv, a["k"], [{"client_id": "t1", "text": "a", "posted_at": two_h, "source_app": "A"},
                         {"client_id": "t2", "text": "b", "posted_at": future, "source_app": "B"},
                         {"client_id": "t3", "text": "c", "posted_at": "garbage", "source_app": "C"}])
    ts = {r.source_app: r.timestamp.replace(tzinfo=timezone.utc) for r in srv.rows(Alert)}
    assert abs((ts["A"] - (NOW() - timedelta(hours=2))).total_seconds()) < 60
    assert abs((ts["B"] - NOW()).total_seconds()) < 60 and abs((ts["C"] - NOW()).total_seconds()) < 60


def test_batch_model_failure_midway_returns_partial(srv):
    a = family_with_child(srv)
    alerts._seen.clear()
    calls = []

    def flaky(t):
        calls.append(t)
        if len(calls) == 2:
            raise FileNotFoundError("model gone")
        return INSULT(t)
    srv.classify_with(flaky)
    r = _batch(srv, a["k"], [{"client_id": f"f{i}", "text": str(i)} for i in range(3)])
    assert r["incomplete"] is True and [x["client_id"] for x in r["results"]] == ["f0"]
    srv.classify_with(lambda t: (_ for _ in ()).throw(FileNotFoundError("model gone")))
    assert srv.fail(alerts.monitor_batch, a["k"],
                    body=MonitorBatchRequest(items=[{"client_id": "z", "text": "x"}]))[0] == 503


def test_batch_limits_and_not_linked(srv):
    with pytest.raises(Exception):
        MonitorBatchRequest(items=[])
    with pytest.raises(Exception):
        MonitorBatchRequest(items=[{"client_id": str(i), "text": "x"} for i in range(51)])
    lone = register(srv, "lone@example.com", "child").access_token
    assert srv.fail(alerts.monitor_batch, lone,
                    body=MonitorBatchRequest(items=[{"client_id": "1", "text": "x"}]))[0] == 400


@pytest.mark.xfail(strict=True, reason="BUG-BATCH-1: the push cooldown looks for pushed alerts with "
                   "timestamp >= now-5min, but batch alerts are stamped with posted_at (up to 24 h ago), "
                   "so a queued batch of N insults from one app sends N pushes. Fix (api/routers/alerts.py "
                   "process_message): keep a pushed_at column (or use the receive time) for the cooldown, "
                   "or push at most once per batch.")
def test_batch_of_late_messages_does_not_push_storm(srv):
    a = family_with_child(srv)
    alerts._seen.clear()
    srv.classify_with(INSULT)
    at = (NOW() - timedelta(hours=1)).isoformat()
    _batch(srv, a["k"], [{"client_id": f"s{i}", "text": f"m{i}", "posted_at": at, "source_app": "WhatsApp",
                          "sender": f"S{i}"} for i in range(6)])
    assert len(srv.pushes) <= 1


# ── /alerts/help alias ───────────────────────────────────────────────────────

def test_alerts_help_alias_always_pushes_without_note(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    n = NOW()
    srv.call(family_admin.update_settings, a["g"], body={
        "quiet_hours": {"enabled": True, "start": (n - timedelta(hours=1)).strftime("%H:%M"),
                        "end": (n + timedelta(hours=1)).strftime("%H:%M")}, "timezone": None,
        "utc_offset_minutes": 0})
    out = srv.call(alerts.help_alias, d["device_token"], body=AlertHelpRequest(note="HELP-NOTE-SECRET " + "x" * 150))
    assert out["notified_guardians"] == 1
    tok, title, body = srv.pushes[-1]
    assert "URGENT" in title and "HELP-NOTE-SECRET" not in title + body
    from api.models import CheckIn
    assert len(srv.rows(CheckIn)[0].note) == 140


def test_status_open_reopens_as_seen(srv):
    from api.schemas import AlertStatusUpdate
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    aid = monitor(srv, a["k"], "x")["alert_id"]
    srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="resolved"))
    out = srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="open"))
    assert out["status"] == "seen" and out["feedback_recorded"] is False


# ── catch-up after quiet / school hours ─────────────────────────────────────

def test_catchup_push_after_quiet_hours(srv):
    a = family_with_child(srv)
    n = NOW()
    quiet = {"quiet_hours": {"enabled": True, "start": (n - timedelta(hours=1)).strftime("%H:%M"),
                             "end": (n + timedelta(hours=1)).strftime("%H:%M")},
             "timezone": None, "utc_offset_minutes": 0}
    srv.call(family_admin.update_settings, a["g"], body=quiet)
    srv.classify_with(INSULT)
    held = monitor(srv, a["k"], "CATCHUP-SECRET")["alert_id"]
    seen = monitor(srv, a["k"], "y", app="B")["alert_id"]
    srv.call(alerts.mark_read, a["g"], alert_id=seen)        # already looked at: not in the catch-up
    assert srv.run(jobs.send_catchups) == 0 and srv.pushes == []          # still quiet
    srv.call(family_admin.update_settings, a["g"], body={"quiet_hours": {"enabled": False}})
    assert srv.run(jobs.send_catchups) == 1
    (tok, title, body), = srv.pushes
    assert "1 alert" in title and "CATCHUP-SECRET" not in title + body
    assert srv.rows(Alert, Alert.id == held)[0].push_decision == "caught_up"
    assert srv.run(jobs.send_catchups) == 0


def test_school_hours_hold_non_urgent_only(srv):
    a = family_with_child(srv)
    n = NOW()
    # shift the family's clock so local time is ~12:00 (school hours must not cross midnight)
    off = 12 * 60 - (n.hour * 60 + n.minute)
    srv.call(family_admin.update_settings, a["g"], body={
        "school_hours": {"enabled": True, "hold_pushes": True, "days": list(range(7)),
                         "start": "11:00", "end": "13:00"},
        "timezone": None, "utc_offset_minutes": off})
    srv.classify_with(INSULT)
    assert monitor(srv, a["k"], "x")["notified"] == "deferred"
    srv.classify_with(THREAT)
    assert monitor(srv, a["k"], "y")["notified"] == "now"


# ── coach / insights ─────────────────────────────────────────────────────────

def test_coach_and_insights_have_no_text_and_are_scoped(srv):
    a = family_with_child(srv, "a", child_id="123456789")
    b = family_with_child(srv, "b", child_id="987654321")
    srv.classify_with(THREAT)
    aid = monitor(srv, a["k"], "COACH-SECRET", sender="Dana")["alert_id"]
    c = srv.call(alerts.coach, a["g"], alert_id=aid, age_band="14-17")
    assert c["alert_id"] == aid and "COACH-SECRET" not in json.dumps(c)
    assert srv.fail(alerts.coach, b["g"], alert_id=aid)[0] == 404
    ins = srv.call(reports.insights, a["g"])
    assert "COACH-SECRET" not in json.dumps(ins, default=str) and "Dana" not in json.dumps(ins, default=str)
    assert srv.fail(reports.insights, b["g"], child_id=a["k_id"])[0] == 404
