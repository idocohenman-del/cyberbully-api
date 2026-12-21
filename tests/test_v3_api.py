"""End-to-end tests for the v3 features (sessions, settings, alert workflow, co-guardians,
audit, check-ins, reports, account deletion/export). Classifier stubbed, throwaway DB.

    python -m pytest tests -q          # needs fastapi, sqlalchemy, httpx (see tests/README.md)
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import api.classifier
from api.models import Alert, AuditLog, CheckIn, Family, ModelFeedback, RefreshToken, User
from conftest import ROOT, family_with_child, register, verdict

THREAT = lambda t: verdict("threat", severity=3)   # noqa: E731
INSULT = lambda t: verdict("insult", severity=2)   # noqa: E731


def _reg(c, email, role, id_number="000000000", first="Test"):
    r = c.post("/auth/register", json={"email": email, "password": "password123", "role": role,
                                       "first_name": first, "last_name": "User", "id_number": id_number})
    assert r.status_code == 201, r.text
    return r.json()


def _h(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def _quiet_now():
    """Quiet hours around the current time (UTC), so the test does not depend on the clock."""
    now = datetime.now(timezone.utc)
    return {"quiet_hours": {"enabled": True, "start": (now - timedelta(hours=1)).strftime("%H:%M"),
                            "end": (now + timedelta(hours=1)).strftime("%H:%M")},
            "timezone": None, "utc_offset_minutes": 0}


def _alert(c, k, text="u r dumb", app="WhatsApp", sender=None):
    r = c.post("/alerts/monitor", headers=k, json={"text": text, "source_app": app, "sender": sender})
    assert r.status_code == 200, r.text
    return r.json()


# ── sessions ──────────────────────────────────────────────────────────────────

def test_login_returns_refresh_token_and_refresh_rotates(client):
    t = _reg(client, "s@example.com", "child")
    assert t["refresh_token"] and t["expires_in"] > 0
    r = client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r.status_code == 200, r.text
    t2 = r.json()
    assert t2["refresh_token"] != t["refresh_token"]
    assert client.get("/family/child-status", headers=_h(t2)).status_code in (200, 404)   # token works


def test_reused_refresh_token_after_grace_ends_all_sessions(client, db):
    t = _reg(client, "s@example.com", "child")
    t2 = client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).json()
    # within the grace window a racing second refresh still works
    assert client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 200
    # an hour later the old token comes back: treated as stolen
    old = db.query(RefreshToken).filter(RefreshToken.rotated == True).all()  # noqa: E712
    for row in old:
        row.revoked_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db.commit()
    assert client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": t2["refresh_token"]}).status_code == 401
    assert client.get("/auth/sessions", headers=_h(t2)).status_code == 401    # access token revoked too


def test_logout_and_logout_all(client):
    t = _reg(client, "s@example.com", "guardian")
    client.put("/auth/fcm-token", headers=_h(t), json={"fcm_token": "dev-1"})
    assert client.post("/auth/logout", json={"refresh_token": t["refresh_token"], "fcm_token": "dev-1"}).status_code == 200
    assert client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401
    t2 = client.post("/auth/login", json={"email": "s@example.com", "password": "password123",
                                          "device": "Pixel"}).json()
    assert [s["device"] for s in client.get("/auth/sessions", headers=_h(t2)).json()] == ["Pixel"]
    assert client.post("/auth/logout-all", headers=_h(t2)).status_code == 200
    assert client.get("/auth/sessions", headers=_h(t2)).status_code == 401


def test_password_change_revokes_old_tokens(client):
    t = _reg(client, "s@example.com", "guardian")
    r = client.put("/auth/password", headers=_h(t),
                   json={"current_password": "wrong-pass", "new_password": "newpassword1"})
    assert r.status_code == 401
    r = client.put("/auth/password", headers=_h(t),
                   json={"current_password": "password123", "new_password": "newpassword1"})
    assert r.status_code == 200, r.text
    assert client.get("/auth/sessions", headers=_h(t)).status_code == 401        # old access token
    assert client.get("/auth/sessions", headers=_h(r.json())).status_code == 200
    assert client.post("/auth/login", json={"email": "s@example.com", "password": "newpassword1"}).status_code == 200


# ── alert status workflow + feedback ─────────────────────────────────────────

def test_status_workflow_and_feedback_opt_in(client, db, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    a1 = _alert(client, k, "you are so dumb")["alert_id"]
    a2 = _alert(client, k, "great goal dummy haha", app="Instagram")["alert_id"]
    assert client.get("/alerts", headers=g).json()[0]["status"] == "new"

    r = client.put(f"/alerts/{a1}/status", headers=g, json={"status": "false_positive"})
    assert r.status_code == 200 and r.json() == {"status": "false_positive", "feedback_recorded": True,
                                                 "text_shared": False}
    fb = db.query(ModelFeedback).one()
    assert fb.verdict == "false_positive" and fb.text is None and fb.categories == "insult"

    r = client.put(f"/alerts/{a2}/status", headers=g,
                   json={"status": "false_positive", "share_text": True, "note": "friends joking"})
    assert r.json()["text_shared"] is True
    db.expire_all()
    assert db.query(ModelFeedback).filter(ModelFeedback.alert_id == a2).one().text == "great goal dummy haha"

    # back to "seen" withdraws the verdict; deleting the alert deletes the shared text
    client.put(f"/alerts/{a1}/status", headers=g, json={"status": "seen"})
    client.delete(f"/alerts/{a2}", headers=g)
    db.expire_all()
    rows = db.query(ModelFeedback).all()
    assert len(rows) == 1 and rows[0].text is None and rows[0].alert_id is None

    assert client.put(f"/alerts/{a1}/status", headers=g, json={"status": "bogus"}).status_code == 422
    actions = [r.action for r in db.query(AuditLog).all()]
    assert actions.count("alert.status") == 3 and "alert.delete" in actions


def test_alert_filters_and_new_fields(client, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    a1 = _alert(client, k)["alert_id"]
    _alert(client, k, "again")
    client.put(f"/alerts/{a1}/read", headers=g)
    all_ = client.get("/alerts", headers=g).json()
    assert len(all_) == 2 and {"status", "guardian_note", "scores"} <= set(all_[0])
    assert all_[0]["scores"] == {"insult": 0.95}
    assert [a["id"] for a in client.get("/alerts?status=seen", headers=g).json()] == [a1]
    assert len(client.get("/alerts?status=new", headers=g).json()) == 1
    assert len(client.get("/alerts?limit=1", headers=g).json()) == 1
    assert client.get("/alerts?min_severity=3", headers=g).json() == []
    assert client.get("/alerts?status=nope", headers=g).status_code == 422
    assert client.get("/alerts?since=not-a-date", headers=g).status_code == 422


def test_explain_digest_senders_have_no_text(client, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", THREAT)
    aid = _alert(client, k, "SECRET-TEXT watch ur back", app="Snapchat", sender="Mike")["alert_id"]
    e = client.get(f"/alerts/{aid}/explain", headers=g)
    assert e.status_code == 200 and e.json()["severity"]["label"] == "High risk"
    d = client.get("/alerts/digest", headers=g).json()
    assert d["total"] == 1 and d["children"][0]["high"] == 1
    s = client.get("/alerts/senders", headers=g).json()
    assert s[0]["sender"] == "Mike" and s[0]["alerts"] == 1
    for body in (e.text, client.get("/alerts/digest", headers=g).text, client.get("/alerts/senders", headers=g).text):
        assert "SECRET-TEXT" not in body


def test_explain_scoped_to_family(client, monkeypatch):
    g1, k1 = family_with_child(client, prefix="a", child_id="123456789")
    g2, _ = family_with_child(client, prefix="b", child_id="987654321")
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    aid = _alert(client, k1)["alert_id"]
    assert client.get(f"/alerts/{aid}/explain", headers=g2).status_code == 404
    assert client.put(f"/alerts/{aid}/status", headers=g2, json={"status": "resolved"}).status_code == 404


# ── family settings ──────────────────────────────────────────────────────────

def test_settings_roundtrip_and_validation(client, db):
    g, k = family_with_child(client)
    s = client.get("/family/settings", headers=g).json()
    assert s["settings"]["push_mode"] == "instant" and "threat" in s["limits"]["cannot_be_off"]
    r = client.put("/family/settings", headers=g, json={"sensitivity": {"self_harm": "off"}})
    assert r.status_code == 422 and "cannot be turned off" in r.text
    r = client.put("/family/settings", headers=g, json={"monitored_apps": ["WhatsApp"], "retention_days": 7})
    assert r.status_code == 200 and r.json()["settings"]["monitored_apps"] == ["WhatsApp"]
    assert client.get("/family/child-config", headers=k).json()["monitored_apps"] == ["WhatsApp"]
    assert client.get("/family/settings", headers=k).status_code == 403
    assert db.query(AuditLog).filter(AuditLog.action == "settings.update").count() == 1


def test_unmonitored_app_is_not_classified(client, db, monkeypatch):
    g, k = family_with_child(client)
    client.put("/family/settings", headers=g, json={"monitored_apps": ["WhatsApp"]})
    calls = []
    monkeypatch.setattr(api.classifier, "classify", lambda t: calls.append(t) or verdict("insult"))
    r = _alert(client, k, app="TikTok")
    assert r == {"flagged": False, "severity": 0, "skipped": "app_not_monitored"} and calls == []
    assert _alert(client, k, app="WhatsApp")["flagged"] is True
    assert db.query(Alert).count() == 1


def test_sensitivity_off_and_high(client, db, monkeypatch):
    g, k = family_with_child(client)
    client.put("/family/settings", headers=g, json={"sensitivity": {"insult": "off", "exclusion": "high"}})
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    assert _alert(client, k)["flagged"] is False
    monkeypatch.setattr(api.classifier, "classify", lambda t: {
        "prob_bully": 0.45, "categories": {"exclusion": 0.45}, "flagged": [], "severity": 1})
    n = len(client.pushes)
    r = _alert(client, k, "maybe dont come")
    assert r["flagged"] is True and r["severity"] == 1 and r["notified"] == "deferred"
    assert len(client.pushes) == n and db.query(Alert).one().severity == 1


def test_quiet_hours_defer_but_severity3_pushes(client, monkeypatch):
    g, k = family_with_child(client)
    assert client.put("/family/settings", headers=g, json=_quiet_now()).status_code == 200
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    assert _alert(client, k)["notified"] == "deferred" and client.pushes == []
    monkeypatch.setattr(api.classifier, "classify", THREAT)
    assert _alert(client, k, "watch ur back")["notified"] == "now"
    assert len(client.pushes) == 1 and client.pushes[0][0].startswith("URGENT")


def test_urgent_only_mode(client, monkeypatch):
    g, k = family_with_child(client)
    r = client.put("/family/settings", headers=g, json={"push_mode": "urgent_only"})
    assert r.json()["settings"]["daily_digest"] is True
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    _alert(client, k)
    assert client.pushes == []


def test_daily_digest_job(client, db, monkeypatch):
    from api.jobs import send_due_digests
    g, k = family_with_child(client)
    client.put("/family/settings", headers=g, json={"daily_digest": True, "digest_hour": 0,
                                                    "timezone": None, "utc_offset_minutes": 0})
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    _alert(client, k)
    client.pushes.clear()
    now = datetime.now(timezone.utc) + timedelta(seconds=5)
    assert send_due_digests(db, now) == 1
    assert client.pushes[0][0] == "Daily summary: 1 alert"
    assert send_due_digests(db, now + timedelta(minutes=10)) == 0        # once a day


def test_family_retention_shorter_than_server(client, db, monkeypatch):
    from api.retention import purge_expired
    g, k = family_with_child(client)
    client.put("/family/settings", headers=g, json={"retention_days": 3})
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    _alert(client, k)
    a = db.query(Alert).one()
    a.timestamp = datetime.now(timezone.utc) - timedelta(days=4)
    db.commit()
    assert purge_expired(db)["alerts"] == 1 and db.query(Alert).count() == 0


# ── co-guardians ─────────────────────────────────────────────────────────────

def test_second_guardian_sees_alerts_and_gets_pushes(client, db, monkeypatch):
    g, k = family_with_child(client)
    owner_family = client.get("/family/members", headers=g).json()["family_id"]
    inv = client.post("/family/guardians/invite", headers=g).json()
    assert len(inv["code"]) == 10

    g2 = register(client, "dad@example.com", "guardian", "222222222", "Dad")
    client.post("/family/create", headers=g2)            # the app does this on first open
    client.put("/auth/fcm-token", headers=g2, json={"fcm_token": "dad-device"})
    r = client.post("/family/guardians/join", headers=g2, json={"code": inv["code"].lower()})
    assert r.status_code == 200 and r.json()["family_id"] == owner_family
    assert client.post("/family/guardians/join", headers=g2, json={"code": inv["code"]}).status_code == 404  # single use
    assert db.query(Family).count() == 1                  # the empty family was removed
    assert client.post("/family/create", headers=g2).json()["family_id"] == owner_family

    monkeypatch.setattr(api.classifier, "classify", THREAT)
    _alert(client, k)
    assert {tok for tok, _ in client.pushes_to} == {"guardian-device", "dad-device"}
    assert len(client.get("/alerts", headers=g2).json()) == 1
    names = [x["first_name"] for x in client.get("/family/guardians", headers=g).json()["guardians"]]
    assert names == ["Parent", "Dad"]

    # only the owner invites; the co-guardian can leave; the owner can remove
    assert client.post("/family/guardians/invite", headers=g2).status_code == 403
    dad_id = db.query(User).filter(User.email == "dad@example.com").one().id
    assert client.delete(f"/family/guardians/{dad_id}", headers=g).status_code == 200
    assert client.get("/alerts", headers=g2).json() == []


def test_guardian_with_children_cannot_join_another_family(client):
    g1, _ = family_with_child(client, prefix="a", child_id="123456789")
    g2, _ = family_with_child(client, prefix="b", child_id="987654321")
    code = client.post("/family/guardians/invite", headers=g1).json()["code"]
    assert client.post("/family/guardians/join", headers=g2, json={"code": code}).status_code == 409


def test_child_cannot_join_two_families(client):
    family_with_child(client, prefix="a", child_id="123456789")
    g2 = register(client, "g2@example.com", "guardian", "333333333")
    code2 = client.post("/family/create", headers=g2).json()["invite_code"]
    client.post("/family/registered-children", headers=g2,
                json={"first_name": "Kid", "last_name": "User", "id_number": "123456789"})
    k = {"Authorization": "Bearer " + client.post("/auth/login", json={
        "email": "a-child@example.com", "password": "password123"}).json()["access_token"]}
    assert client.post("/family/join", headers=k, json={"invite_code": code2}).status_code == 409


def test_invite_rotation_and_audit(client):
    g, _ = family_with_child(client)
    old = client.get("/family/members", headers=g).json()["invite_code"]
    new = client.post("/family/invite/rotate", headers=g).json()["invite_code"]
    assert new != old
    outsider = register(client, "x@example.com", "child", "444444444")
    assert client.post("/family/join", headers=outsider, json={"invite_code": old}).status_code == 404
    log = client.get("/family/audit", headers=g).json()
    assert log[0]["action"] == "invite.rotate" and log[0]["actor_name"] == "Parent User"
    assert {"registered_child.add"} <= {e["action"] for e in log}


# ── check-ins and the help button ────────────────────────────────────────────

def test_checkin_roundtrip(client, db):
    g, k = family_with_child(client)
    client.put("/auth/fcm-token", headers=k, json={"fcm_token": "kid-device"})
    child_id = db.query(User).filter(User.role == "child").one().id
    tpl = client.get("/checkins/templates", headers=g).json()[0]["id"]
    r = client.post("/checkins", headers=g, json={"child_id": child_id, "template_id": tpl})
    assert r.status_code == 201 and r.json()["pushed"] is True
    assert client.pushes_to[-1] == ("kid-device", "Parent checked in")
    pend = client.get("/checkins/pending", headers=k).json()
    assert len(pend) == 1 and pend[0]["from"] == "Parent"
    r = client.post(f"/checkins/{pend[0]['id']}/reply", headers=k, json={"response": "talk", "note": "after school"})
    assert r.status_code == 200 and r.json()["notified_guardians"] == 1
    assert client.pushes[-1][0] == "Kid would like to talk" and "after school" not in client.pushes[-1][1]
    assert client.get("/checkins/pending", headers=k).json() == []
    assert client.post(f"/checkins/{pend[0]['id']}/reply", headers=k, json={"response": "ok"}).status_code == 409
    listed = client.get("/checkins", headers=g).json()
    assert listed[0]["response"] == "talk" and listed[0]["note"] == "after school"


def test_checkin_limits_and_scope(client, db):
    g, k = family_with_child(client)
    child_id = db.query(User).filter(User.role == "child").one().id
    for _ in range(5):
        assert client.post("/checkins", headers=g, json={"child_id": child_id, "message": "hi"}).status_code == 201
    assert client.post("/checkins", headers=g, json={"child_id": child_id, "message": "hi"}).status_code == 429
    g2 = register(client, "other@example.com", "guardian", "555555555")
    client.post("/family/create", headers=g2)
    assert client.post("/checkins", headers=g2, json={"child_id": child_id, "message": "hi"}).status_code == 404
    client.put("/family/settings", headers=g, json={"checkins_enabled": False})
    assert client.get("/family/child-config", headers=k).json()["checkins_enabled"] is False


def test_help_button_always_pushes(client, db):
    g, k = family_with_child(client)
    client.put("/family/settings", headers=g, json=_quiet_now())
    r = client.post("/checkins/help", headers=k, json={"kind": "help", "note": "in the group chat"})
    assert r.status_code == 201 and r.json()["notified_guardians"] == 1
    assert client.pushes[-1][0].startswith("URGENT") and "group chat" not in client.pushes[-1][1]
    n = len(client.pushes)
    assert client.post("/checkins/help", headers=k, json={"kind": "ok"}).json()["notified_guardians"] == 0
    assert len(client.pushes) == n
    help_id = r.json()["id"]
    assert client.put(f"/checkins/{help_id}/ack", headers=g).json()["acknowledged"] is True
    mine = client.get("/checkins/mine", headers=k).json()
    assert {m["response"] for m in mine} == {"help", "ok"}
    assert next(m for m in mine if m["id"] == help_id)["acknowledged"] is True
    assert client.post("/checkins/help", headers=g, json={"kind": "help"}).status_code == 403


# ── wellbeing report ─────────────────────────────────────────────────────────

def test_wellbeing_report(client, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    for i in range(3):
        _alert(client, k, f"SECRET-TEXT {i}", sender="Dana")
    client.post("/checkins/help", headers=k, json={"kind": "help"})
    r = client.get("/reports/wellbeing", headers=g)
    assert r.status_code == 200
    rep = r.json()["children"][0]
    assert rep["alerts_total"] == 3 and rep["repeat_senders"] == 1 and rep["help_requests"] == 1
    assert rep["trend"] == "new" and rep["summary"]
    assert "SECRET-TEXT" not in r.text and "Dana" not in r.text
    assert client.get("/reports/wellbeing?child_id=nobody", headers=g).status_code == 404
    assert client.get("/reports/wellbeing", headers=k).status_code == 403


# ── account deletion and export ──────────────────────────────────────────────

def test_export_guardian_and_child(client, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    aid = _alert(client, k, "you are dumb")["alert_id"]
    client.put(f"/alerts/{aid}/status", headers=g, json={"status": "resolved", "note": "talked"})
    ge = client.get("/auth/export", headers=g).json()
    assert ge["account"]["email"] == "a-guardian@example.com" and ge["account"]["id_number"] == "******111"
    assert ge["alerts"][0]["message_text"] == "you are dumb" and ge["alerts"][0]["guardian_note"] == "talked"
    assert ge["family"]["registered_children"][0]["id_number"] == "******789"
    ke = client.get("/auth/export", headers=k).json()
    assert ke["alerts"][0]["message_text"] == "you are dumb" and "guardian_note" not in ke["alerts"][0]
    assert "111111111" not in json.dumps(ge) and "123456789" not in json.dumps(ke)


def test_delete_guardian_account_deletes_family(client, db, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    _alert(client, k)
    bad = client.post("/auth/delete-account", headers=g, json={"password": "password123", "confirm": "yes"})
    assert bad.status_code == 422
    assert client.post("/auth/delete-account", headers=g,
                       json={"password": "nope-nope", "confirm": "DELETE"}).status_code == 401
    r = client.post("/auth/delete-account", headers=g, json={"password": "password123", "confirm": "DELETE"})
    assert r.status_code == 200 and r.json()["family"] == "deleted"
    db.expire_all()
    assert db.query(Family).count() == 0 and db.query(Alert).count() == 0
    assert db.query(User).filter(User.role == "guardian").count() == 0
    assert db.query(User).filter(User.role == "child").count() == 1           # child keeps own account
    assert client.get("/alerts", headers=g).status_code == 401


def test_delete_owner_hands_family_to_coguardian(client, db, monkeypatch):
    g, k = family_with_child(client)
    code = client.post("/family/guardians/invite", headers=g).json()["code"]
    g2 = register(client, "dad@example.com", "guardian", "222222222", "Dad")
    client.post("/family/guardians/join", headers=g2, json={"code": code})
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    _alert(client, k)
    r = client.post("/auth/delete-account", headers=g, json={"password": "password123", "confirm": "DELETE"})
    assert r.json()["family"] == "transferred to the other guardian"
    assert len(client.get("/alerts", headers=g2).json()) == 1
    assert client.post("/family/guardians/invite", headers=g2).status_code == 200    # new owner


def test_delete_child_account(client, db, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", INSULT)
    aid = _alert(client, k)["alert_id"]
    client.put(f"/alerts/{aid}/status", headers=g, json={"status": "false_positive", "share_text": True})
    client.post("/checkins/help", headers=k, json={"kind": "ok"})
    r = client.post("/auth/delete-account", headers=k, json={"password": "password123", "confirm": "DELETE"})
    assert r.status_code == 200
    db.expire_all()
    assert db.query(Alert).count() == 0 and db.query(CheckIn).count() == 0 and db.query(ModelFeedback).count() == 0
    assert client.get("/family/members", headers=g).json()["children"] == []
    assert client.get("/family/registered-children", headers=g).json()[0]["linked"] is False


# ── migration of a v2 database ───────────────────────────────────────────────

def test_migration_adds_v3_columns():
    from test_api import OLD_SCHEMA
    tmp = Path(tempfile.mkdtemp(prefix="cbg-migrate3-")) / "old.db"
    con = sqlite3.connect(tmp)
    con.executescript(OLD_SCHEMA)
    con.commit()
    con.close()
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{tmp.as_posix()}", BACKGROUND_JOBS="0")
    code = "from fastapi.testclient import TestClient\nfrom api.main import app\nwith TestClient(app): pass\n"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True)
    con = sqlite3.connect(tmp)
    cols = lambda t: {r[1] for r in con.execute(f"PRAGMA table_info({t})")}  # noqa: E731
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    indexes = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    con.close()
    assert {"status", "status_changed_at", "guardian_note", "scores"} <= cols("alerts")
    assert "token_version" in cols("users")
    assert {"settings", "last_digest_at", "guardian_invite_hash", "guardian_invite_expires"} <= cols("families")
    assert {"refresh_tokens", "family_guardians", "audit_log", "model_feedback", "checkins"} <= tables
    assert "ix_family_members_child_id" in indexes


def test_old_tokens_without_tv_claim_still_work(client, db):
    """Tokens issued by the v2 server (no 'tv'/'typ' claims) keep working until they expire."""
    from jose import jwt
    from api.auth_utils import ALGORITHM, SECRET_KEY
    _reg(client, "old@example.com", "guardian")
    u = db.query(User).one()
    old = jwt.encode({"sub": u.id, "role": "guardian",
                      "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, SECRET_KEY, algorithm=ALGORITHM)
    assert client.get("/auth/sessions", headers={"Authorization": f"Bearer {old}"}).status_code == 200
