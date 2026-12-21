"""Check-ins + help button, wellbeing report, account deletion and data export."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from api.models import (Alert, AuditLog, CheckIn, Family, FamilyGuardian, FamilyMember, ModelFeedback,
                        RefreshToken, RegisteredChild, User)
from api.routers import account, alerts, auth, checkins, family_admin, reports
from api.schemas import (AccountDeleteRequest, AlertStatusUpdate, CheckInCreate, CheckInReply,
                         FCMTokenUpdate, GuardianJoinRequest, HelpSignal)
from directlib import family_with_child, monitor, register, verdict

NOW = lambda: datetime.now(timezone.utc)   # noqa: E731


def _quiet_now(srv, tok):
    n = NOW()
    srv.call(family_admin.update_settings, tok, body={
        "quiet_hours": {"enabled": True, "start": (n - timedelta(hours=1)).strftime("%H:%M"),
                        "end": (n + timedelta(hours=1)).strftime("%H:%M")},
        "timezone": None, "utc_offset_minutes": 0})


def _send(srv, a, **kw):
    return srv.call(checkins.send_checkin, a["g"], body=CheckInCreate(child_id=a["k_id"], **kw))


# ── check-ins ────────────────────────────────────────────────────────────────

def test_checkin_roundtrip_push_has_no_text(srv):
    a = family_with_child(srv)
    srv.call(auth.update_fcm_token, a["k"], body=FCMTokenUpdate(fcm_token="child-device"))
    c = _send(srv, a, message="CHECKIN-SECRET how was school?")
    assert c["pushed"] is True
    tok, title, body = srv.pushes[-1]
    assert tok == "child-device" and "CHECKIN-SECRET" not in title + body
    pend = srv.call(checkins.pending, a["k"])
    assert pend[0]["message"].startswith("CHECKIN-SECRET") and pend[0]["from"] == "Parent"
    out = srv.call(checkins.reply, a["k"], checkin_id=c["id"], body=CheckInReply(response="talk", note="NOTE-SECRET"))
    assert out["notified_guardians"] == 1
    tok, title, body = srv.pushes[-1]
    assert tok == "guardian-device" and "talk" in title and "NOTE-SECRET" not in title + body
    assert srv.call(checkins.pending, a["k"]) == []
    assert srv.fail(checkins.reply, a["k"], checkin_id=c["id"], body=CheckInReply(response="ok"))[0] == 409
    acked = srv.call(checkins.acknowledge, a["g"], checkin_id=c["id"])
    assert acked["acknowledged"] and srv.call(checkins.my_signals, a["k"])[0]["acknowledged"]


def test_checkin_templates_limits_and_switch(srv):
    a = family_with_child(srv)
    ids = [t["id"] for t in srv.call(checkins.templates, a["g"])]
    assert "proud" in ids
    assert srv.fail(checkins.send_checkin, a["g"], body=CheckInCreate(child_id=a["k_id"]))[0] == 422
    assert srv.fail(checkins.send_checkin, a["g"], body=CheckInCreate(child_id=a["k_id"], template_id="nope"))[0] == 422
    for _ in range(checkins.MAX_CHECKINS_PER_DAY):
        _send(srv, a, template_id="proud")
    assert srv.fail(checkins.send_checkin, a["g"], body=CheckInCreate(child_id=a["k_id"], template_id="proud"))[0] == 429
    srv.call(family_admin.update_settings, a["g"], body={"checkins_enabled": False})
    assert srv.fail(checkins.send_checkin, a["g"], body=CheckInCreate(child_id=a["k_id"], template_id="proud"))[0] == 409


def test_help_always_pushes_even_in_quiet_hours(srv):
    a = family_with_child(srv)
    _quiet_now(srv, a["g"])
    out = srv.call(checkins.help_signal, a["k"], body=HelpSignal(kind="help", note="HELP-SECRET"))
    assert out["notified_guardians"] == 1
    tok, title, body = srv.pushes[-1]
    assert "URGENT" in title and "HELP-SECRET" not in title + body
    ok = srv.call(checkins.help_signal, a["k"], body=HelpSignal(kind="ok"))
    assert ok["notified_guardians"] == 0 and len(srv.pushes) == 1


def test_non_urgent_reply_is_quiet_in_quiet_hours_but_help_reply_pushes(srv):
    a = family_with_child(srv)
    c1, c2 = _send(srv, a, template_id="proud"), _send(srv, a, template_id="friends")
    _quiet_now(srv, a["g"])
    assert srv.call(checkins.reply, a["k"], checkin_id=c1["id"], body=CheckInReply(response="ok"))["notified_guardians"] == 0
    assert srv.call(checkins.reply, a["k"], checkin_id=c2["id"], body=CheckInReply(response="help"))["notified_guardians"] == 1


def test_help_with_no_guardian_device_reports_zero(srv):
    a = family_with_child(srv, fcm=None)
    assert srv.call(checkins.help_signal, a["k"], body=HelpSignal(kind="help"))["notified_guardians"] == 0


def test_unlinked_child_help_is_400(srv):
    k = register(srv, "lone@example.com", "child").access_token
    assert srv.fail(checkins.help_signal, k, body=HelpSignal(kind="help"))[0] == 400


# ── wellbeing report ─────────────────────────────────────────────────────────

def test_wellbeing_counts_trend_and_no_text(srv):
    a = family_with_child(srv)
    srv.classify_with(lambda t: verdict("insult"))
    for i in range(3):
        monitor(srv, a["k"], f"WB-SECRET {i}", sender="Dana")
    old = monitor(srv, a["k"], "older", sender="Dana")["alert_id"]
    srv.set(Alert, old, timestamp=NOW() - timedelta(days=10))
    rep = srv.call(reports.wellbeing, a["g"])
    ch = rep["children"][0]
    assert ch["alerts_total"] == 3 and ch["previous_period_total"] == 1 and ch["trend"] == "up"
    assert ch["repeat_senders"] == 1 and ch["by_category"] == {"insult": 3}
    assert "WB-SECRET" not in json.dumps(rep) and "Dana" not in json.dumps(rep)
    assert rep["comparison_complete"] is True


@pytest.mark.xfail(strict=True, reason="BUG-REP-1: by_day lists the `days` dates starting at start's "
                   "local date, so TODAY is missing and today's alerts are counted in alerts_total but "
                   "not in by_day. Fix (api/reports.py wellbeing_report): iterate i in range(days + 1) "
                   "and drop the first day if it has nothing, or build dates from end backwards.")
def test_wellbeing_by_day_includes_today(srv):
    a = family_with_child(srv)
    srv.classify_with(lambda t: verdict("insult"))
    monitor(srv, a["k"], "today")
    ch = srv.call(reports.wellbeing, a["g"])["children"][0]
    assert sum(d["alerts"] for d in ch["by_day"]) == ch["alerts_total"] == 1


# ── account deletion / export ────────────────────────────────────────────────

def test_delete_requires_password_and_confirm(srv):
    a = family_with_child(srv)
    assert srv.fail(account.delete_account, a["g"], body=AccountDeleteRequest(password="wrong-pass", confirm="DELETE"))[0] == 401
    with pytest.raises(Exception):
        AccountDeleteRequest(password="password123", confirm="delete")
    assert srv.count(User) == 2


def test_delete_owner_without_co_guardian_deletes_family_data(srv):
    a = family_with_child(srv)
    srv.classify_with(lambda t: verdict("insult"))
    aid = monitor(srv, a["k"], "GONE-SECRET")["alert_id"]
    srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="resolved", share_text=True))
    out = srv.call(account.delete_account, a["g"], body=AccountDeleteRequest(password="password123", confirm="DELETE"))
    assert out == {"status": "deleted", "family": "deleted"}
    for m in (Family, Alert, ModelFeedback, AuditLog, RegisteredChild, FamilyMember, CheckIn):
        assert srv.count(m) == 0, m.__name__
    assert not any("GONE-SECRET" in v for v in srv.all_stored_values())
    assert [u.role for u in srv.rows(User)] == ["child"]          # the child keeps their account
    assert srv.rows(RefreshToken, RefreshToken.user_id == a["g_id"]) == []


def test_delete_owner_hands_family_to_co_guardian(srv):
    a = family_with_child(srv)
    code = srv.call(family_admin.invite_guardian, a["g"])["code"]
    co = register(srv, "co@example.com", "guardian").access_token
    srv.call(family_admin.join_as_guardian, co, body=GuardianJoinRequest(code=code))
    out = srv.call(account.delete_account, a["g"], body=AccountDeleteRequest(password="password123", confirm="DELETE"))
    assert out["family"] == "transferred to the other guardian"
    fam = srv.rows(Family)[0]
    assert fam.guardian_id != a["g_id"] and srv.count(FamilyGuardian) == 0
    assert srv.call(family_admin.list_guardians, co)["guardians"][0]["is_me"] is True


def test_delete_child_removes_their_alerts_and_unlinks(srv):
    a = family_with_child(srv)
    srv.classify_with(lambda t: verdict("insult"))
    monitor(srv, a["k"], "x")
    out = srv.call(account.delete_account, a["k"], body=AccountDeleteRequest(password="password123", confirm="DELETE"))
    assert out["family"] == "left"
    assert srv.count(Alert) == 0 and srv.count(FamilyMember) == 0
    assert srv.rows(RegisteredChild)[0].linked_child_id is None


def test_deleted_users_tokens_stop_working(srv):
    a = family_with_child(srv)
    srv.call(account.delete_account, a["k"], body=AccountDeleteRequest(password="password123", confirm="DELETE"))
    with srv.session() as db, pytest.raises(Exception):
        srv.user(a["k"], db)


def test_export_masks_ids_and_hides_guardian_notes_from_child(srv):
    a = family_with_child(srv)
    srv.classify_with(lambda t: verdict("insult"))
    aid = monitor(srv, a["k"], "EXPORT-TEXT")["alert_id"]
    srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="resolved", note="NOTE-PRIVATE"))
    g = srv.call(account.export_data, a["g"])
    k = srv.call(account.export_data, a["k"])
    gs, ks = json.dumps(g), json.dumps(k)
    assert "123456789" not in gs + ks and "111111111" not in gs
    assert g["account"]["id_number"] == "******111" and g["family"]["registered_children"][0]["id_number"] == "******789"
    assert "NOTE-PRIVATE" in gs and "NOTE-PRIVATE" not in ks
    assert "EXPORT-TEXT" in ks            # the child's own data (by design, docs/FEATURES.md)
    assert "password_hash" not in gs and "token_hash" not in gs
    assert any(r["action"] == "data.export" for r in srv.call(family_admin.get_audit, a["g"]))
