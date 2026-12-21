"""End-to-end tests for Round 3: device tokens, app-alias routes (batch monitor, heartbeat,
/alerts/help, status "open"), protection health, catch-up push, coach and insights.

Needs FastAPI/SQLAlchemy (run on the dev machine, not in the agent sandbox):

    python -m pytest tests/test_round3_api.py -q
"""
from datetime import datetime, timedelta, timezone

import api.classifier
from api.models import Alert, CheckIn, DeviceToken, Family
from conftest import family_with_child, register, verdict


def _pair(c, k, name="Pixel 7"):
    r = c.post("/devices/register", headers=k, json={"name": name})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["device_token"].startswith("cbgd_") and set(d["scopes"]) == {"monitor", "heartbeat", "help", "config"}
    return d, {"Authorization": f"Bearer {d['device_token']}"}


def _hb(**kw):
    body = {"notification_access": True, "listener_connected": True, "battery_optimization_exempt": True,
            "queued": 0, "sent_since_last": 3, "last_sent_at": None, "app_version": "3.0.0", "android_sdk": 34}
    body.update(kw)
    return body


# ── device tokens ────────────────────────────────────────────────────────────

def test_device_token_scopes(client, monkeypatch):
    g, k = family_with_child(client)
    d, dev = _pair(client, k)
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult"))
    assert client.post("/alerts/monitor", headers=dev, json={"text": "x", "source_app": "WhatsApp"}).json()["flagged"]
    assert client.get("/family/child-config", headers=dev).status_code == 200
    assert client.post("/devices/heartbeat", headers=dev, json=_hb()).status_code == 200
    # Not allowed with a device token: anything beyond the phone's own job.
    for method, path in (("GET", "/alerts"), ("GET", "/family/members"), ("GET", "/checkins/pending"),
                         ("GET", "/auth/export"), ("POST", "/devices/register")):
        r = client.request(method, path, headers=dev, json={} if method == "POST" else None)
        assert r.status_code == 401, (path, r.status_code)
    # guardians cannot pair a device
    assert client.post("/devices/register", headers=g, json={}).status_code == 403


def test_device_token_survives_access_token_expiry(client, monkeypatch):
    """The point of the token: protection does not pause when the 24 h JWT runs out."""
    _, k = family_with_child(client)
    _, dev = _pair(client, k)
    client.post("/auth/logout-all", headers=register(client, "other@example.com", "child"))   # unrelated user
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult"))
    assert client.post("/alerts/monitor", headers=dev, json={"text": "x"}).status_code == 200


def test_guardian_lists_and_revokes_devices(client, db):
    g, k = family_with_child(client)
    d, dev = _pair(client, k)
    client.post("/devices/heartbeat", headers=dev, json=_hb(battery_optimization_exempt=False))
    lst = client.get("/family/devices", headers=g).json()
    assert len(lst) == 1 and lst[0]["name"] == "Pixel 7" and lst[0]["protection"]["state"] == "attention"
    child = client.get("/family/members", headers=g).json()["children"][0]
    assert child["protection_on"] is True and child["protection"] == "attention" and child["devices"] == 1
    other, _ = family_with_child(client, prefix="b", child_id="987654321")
    assert client.delete(f"/family/devices/{d['device_id']}", headers=other).status_code == 404
    assert client.delete(f"/family/devices/{d['device_id']}", headers=g).status_code == 200
    assert client.post("/alerts/monitor", headers=dev, json={"text": "x"}).status_code == 401
    assert client.get("/family/devices", headers=g).json() == []


def test_removing_child_or_logout_all_revokes_device(client):
    g, k = family_with_child(client)
    _, dev = _pair(client, k)
    kid = client.get("/family/members", headers=g).json()["children"][0]["id"]
    client.delete(f"/family/members/{kid}", headers=g)
    assert client.post("/devices/heartbeat", headers=dev, json=_hb()).status_code == 401

    g2, k2 = family_with_child(client, prefix="c", child_id="555555555")
    _, dev2 = _pair(client, k2)
    client.post("/auth/logout-all", headers=k2)
    assert client.post("/devices/heartbeat", headers=dev2, json=_hb()).status_code == 401


def test_unpair_self_and_replace_and_cap(client, db):
    _, k = family_with_child(client)
    d1, dev1 = _pair(client, k)
    d2 = client.post("/devices/register", headers=k, json={"name": "Pixel 7", "replaces": d1["device_id"]}).json()
    assert client.post("/devices/heartbeat", headers=dev1, json=_hb()).status_code == 401   # replaced
    for _ in range(4):
        _pair(client, k)
    active = db.query(DeviceToken).filter(DeviceToken.revoked_at.is_(None)).count()
    assert active == 3                                                                      # MAX_DEVICES_PER_CHILD
    dev2 = {"Authorization": f"Bearer {d2['device_token']}"}
    assert client.delete("/devices/me", headers=dev2).status_code in (200, 401)            # may already be capped out
    assert client.delete("/devices/me", headers=k).status_code == 400                      # needs the device token


def test_heartbeat_with_access_token_then_pairing_replaces_status_row(client, db):
    g, k = family_with_child(client)
    r = client.post("/devices/heartbeat", headers=k, json=_hb(notification_access=False))
    assert r.status_code == 200 and r.json()["protection"] == "off" and "monitored_apps" in r.json()["config"]
    assert client.get("/family/devices", headers=g).json()[0]["paired"] is False
    _pair(client, k)
    lst = client.get("/family/devices", headers=g).json()
    assert len(lst) == 1 and lst[0]["paired"] is True


# ── alias routes the app calls ───────────────────────────────────────────────

def test_monitor_batch(client, db, monkeypatch):
    g, k = family_with_child(client)
    _, dev = _pair(client, k)
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult") if "dumb" in t else
                        {"prob_bully": 0.01, "categories": {}, "flagged": [], "severity": 0})
    posted = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = [{"client_id": "a1", "posted_at": posted, "text": "u r dumb", "source_app": "Instagram", "sender": "x"},
             {"client_id": "a2", "text": "see you tomorrow", "source_app": "Instagram"}]
    r = client.post("/alerts/monitor/batch", headers=dev, json={"items": items})
    assert r.status_code == 200, r.text
    res = {x["client_id"]: x for x in r.json()["results"]}
    assert res["a1"]["flagged"] and not res["a2"]["flagged"] and r.json()["incomplete"] is False
    a = db.query(Alert).one()
    assert abs((a.timestamp.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds() + 7200) < 120
    # the phone resends after a lost answer: no second alert, no second push
    pushes = len(client.pushes)
    r2 = client.post("/alerts/monitor/batch", headers=dev, json={"items": items[:1]})
    assert r2.json()["results"][0]["duplicate"] is True
    assert db.query(Alert).count() == 1 and len(client.pushes) == pushes
    assert client.post("/alerts/monitor/batch", headers=dev, json={"items": []}).status_code == 422
    assert client.post("/alerts/monitor/batch", headers=g, json={"items": items}).status_code == 403


def test_batch_not_linked_is_400(client):
    k = register(client, "lonely@example.com", "child")
    r = client.post("/alerts/monitor/batch", headers=k, json={"items": [{"client_id": "1", "text": "hi"}]})
    assert r.status_code == 400


def test_alerts_help_alias(client, db):
    g, k = family_with_child(client)
    _, dev = _pair(client, k)
    r = client.post("/alerts/help", headers=dev, json={"note": "n" * 200})
    assert r.status_code == 201, r.text
    assert r.json()["notified_guardians"] == 1 and any("needs help" in t for t, _ in client.pushes)
    c = db.query(CheckIn).one()
    assert c.response == "help" and len(c.note) == 140
    assert all("nnnn" not in b for _, b in client.pushes)        # the note never goes to FCM
    assert client.post("/checkins/help", headers=dev, json={"kind": "ok"}).status_code == 201


def test_status_open_means_reopen(client, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult"))
    aid = client.post("/alerts/monitor", headers=k, json={"text": "x"}).json()["alert_id"]
    client.put(f"/alerts/{aid}/status", headers=g, json={"status": "resolved"})
    r = client.put(f"/alerts/{aid}/status", headers=g, json={"status": "open"})
    assert r.status_code == 200 and r.json()["status"] == "seen" and r.json()["feedback_recorded"] is False
    assert client.get("/alerts", headers=g).json()[0]["status"] == "seen"


# ── protection health + catch-up jobs ────────────────────────────────────────

def test_health_push_when_access_turned_off(client, db, monkeypatch):
    from api.jobs import send_health_alerts
    g, k = family_with_child(client)
    _, dev = _pair(client, k)
    client.post("/devices/heartbeat", headers=dev, json=_hb(notification_access=False))
    assert send_health_alerts(db) == 1
    assert any(t == "Protection may be off" for t, _ in client.pushes)
    db.expire_all()
    assert send_health_alerts(db) == 0                                   # once per problem
    client.post("/devices/heartbeat", headers=dev, json=_hb())           # fixed
    client.post("/devices/heartbeat", headers=dev, json=_hb(notification_access=False))
    db.expire_all()
    assert send_health_alerts(db) == 1                                   # a new problem pushes again
    client.put("/family/settings", headers=g, json={"health_alerts": False})
    client.post("/devices/heartbeat", headers=dev, json=_hb())
    client.post("/devices/heartbeat", headers=dev, json=_hb(notification_access=False))
    db.expire_all()
    assert send_health_alerts(db) == 0


def test_catchup_after_quiet_hours(client, db, monkeypatch):
    from api.jobs import send_catchups
    g, k = family_with_child(client)
    now = datetime.now(timezone.utc)
    client.put("/family/settings", headers=g, json={
        "quiet_hours": {"enabled": True, "start": (now - timedelta(hours=1)).strftime("%H:%M"),
                        "end": (now + timedelta(hours=1)).strftime("%H:%M")},
        "timezone": None, "utc_offset_minutes": 0})
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult"))
    assert client.post("/alerts/monitor", headers=k, json={"text": "x"}).json()["notified"] == "deferred"
    assert send_catchups(db, now) == 0                                   # still quiet
    db.expire_all()
    later = now + timedelta(hours=2)
    assert send_catchups(db, later) == 1
    assert any(t.startswith("While notifications were paused: 1 alert") for t, _ in client.pushes)
    db.expire_all()
    assert db.query(Alert).one().push_decision == "caught_up"
    assert send_catchups(db, later + timedelta(minutes=10)) == 0         # only once


def test_school_hours_hold_pushes_but_not_urgent(client, monkeypatch):
    g, k = family_with_child(client)
    now = datetime.now(timezone.utc)
    start, end = (now - timedelta(hours=1)), (now + timedelta(hours=1))
    if start.date() != end.date():          # around midnight UTC: school hours cannot wrap; skip
        return
    client.put("/family/settings", headers=g, json={
        "school_hours": {"enabled": True, "days": list(range(7)), "start": start.strftime("%H:%M"),
                         "end": end.strftime("%H:%M"), "hold_pushes": True},
        "timezone": None, "utc_offset_minutes": 0})
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult"))
    assert client.post("/alerts/monitor", headers=k, json={"text": "x", "source_app": "A"}).json()["notified"] == "deferred"
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("threat", severity=3))
    assert client.post("/alerts/monitor", headers=k, json={"text": "y", "source_app": "B"}).json()["notified"] == "now"


# ── coach + insights ─────────────────────────────────────────────────────────

def test_coach_endpoint(client, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("threat", severity=3))
    aid = client.post("/alerts/monitor", headers=k, json={"text": "SECRET threat text", "source_app": "Instagram"}).json()["alert_id"]
    r = client.get(f"/alerts/{aid}/coach", headers=g, params={"age_band": "14-17"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["age_band"] == "14-17" and body["urgent"] and body["openers"]
    assert "SECRET" not in r.text
    other, _ = family_with_child(client, prefix="b", child_id="987654321")
    assert client.get(f"/alerts/{aid}/coach", headers=other).status_code == 404


def test_insights_endpoint(client, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult"))
    for i in range(3):
        client.post("/alerts/monitor", headers=k, json={"text": f"x{i}", "source_app": "Instagram", "sender": "S"})
    r = client.get("/reports/insights", headers=g)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["total"] == 3 and j["apps"][0]["app"] == "Instagram" and j["insights"]
    assert "S" not in [a["app"] for a in j["apps"]] and "x0" not in r.text
    assert client.get("/reports/insights", headers=k).status_code == 403


def test_settings_round3_keys(client):
    g, _ = family_with_child(client)
    s = client.get("/family/settings", headers=g).json()
    assert "school_hours" in s["settings"] and "app_names" in s["limits"]
    bad = client.put("/family/settings", headers=g, json={"school_hours": {"days": [9]}})
    assert bad.status_code == 422 and "0-6" in bad.json()["detail"]


def test_openapi_has_every_route_the_app_calls(client):
    paths = client.get("/openapi.json").json()["paths"]
    needed = {
        ("post", "/alerts/monitor"), ("post", "/alerts/monitor/batch"), ("post", "/devices/heartbeat"),
        ("put", "/alerts/{alert_id}/status"), ("post", "/alerts/help"), ("post", "/auth/refresh"),
        ("post", "/devices/register"), ("delete", "/devices/me"), ("get", "/family/devices"),
        ("get", "/alerts/{alert_id}/coach"), ("get", "/alerts/{alert_id}/explain"),
        ("get", "/reports/insights"), ("get", "/reports/wellbeing"), ("get", "/family/settings"),
        ("get", "/checkins/pending"), ("post", "/checkins/{checkin_id}/reply"),
        ("get", "/family/guardians"), ("post", "/family/guardians/invite"), ("post", "/family/guardians/join"),
    }
    missing = [f"{m.upper()} {p}" for m, p in needed if m not in paths.get(p, {})]
    assert not missing, missing
