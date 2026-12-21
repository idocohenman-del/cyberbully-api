"""End-to-end API tests with the classifier stubbed out (no model needed)."""
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import api.classifier
from api.models import Alert, RegisteredChild, User
from conftest import ROOT, SAFE, family_with_child, register, verdict


def _hex64(v):
    return isinstance(v, str) and len(v) == 64 and all(ch in "0123456789abcdef" for ch in v)


# ── auth ──────────────────────────────────────────────────────────────────────

def test_register_and_login_lowercase_email(client):
    register(client, "Mixed.Case@Example.COM", "guardian")
    r = client.post("/auth/login", json={"email": "mixed.case@example.com", "password": "password123"})
    assert r.status_code == 200 and r.json()["role"] == "guardian"
    r = client.post("/auth/login", json={"email": "MIXED.CASE@example.com", "password": "wrong-pass"})
    assert r.status_code == 401


def test_short_password_rejected(client):
    r = client.post("/auth/register", json={"email": "a@b.com", "password": "123", "role": "child",
                                            "first_name": "A", "last_name": "B", "id_number": "1"})
    assert r.status_code == 422


# ── family join + ID numbers ──────────────────────────────────────────────────

def test_join_requires_registered_id(client):
    g = register(client, "g@example.com", "guardian", "111111111")
    code = client.post("/family/create", headers=g).json()["invite_code"]
    stranger = register(client, "stranger@example.com", "child", "555555555")
    # nobody registered yet → rejected
    assert client.post("/family/join", headers=stranger, json={"invite_code": code}).status_code == 403
    client.post("/family/registered-children", headers=g,
                json={"first_name": "Kid", "last_name": "U", "id_number": "123456789"})
    # wrong ID → rejected; the old client-side skip flag is ignored
    r = client.post("/family/join", headers=stranger, json={"invite_code": code, "skip_verification": True})
    assert r.status_code == 403
    kid = register(client, "kid@example.com", "child", "123456789")
    assert client.post("/family/join", headers=kid, json={"invite_code": code}).status_code == 200


def test_id_numbers_hashed_and_masked(client, db):
    g, _ = family_with_child(client, child_id="123456789")
    for row in db.query(User).all() + db.query(RegisteredChild).all():
        assert _hex64(row.id_number), row.id_number
    listed = client.get("/family/registered-children", headers=g).json()
    assert listed[0]["id_number"] == "******789"
    assert "123456789" not in client.get("/family/registered-children", headers=g).text


# ── monitor: the server decides ───────────────────────────────────────────────

def test_safe_messages_are_not_stored(client, db):
    _, k = family_with_child(client)
    r = client.post("/alerts/monitor", headers=k, json={"text": "see you at practice", "source_app": "WhatsApp"})
    assert r.status_code == 200 and r.json()["flagged"] is False
    assert db.query(Alert).count() == 0


def test_flagged_message_stored_trimmed(client, db, monkeypatch):
    _, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult"))
    r = client.post("/alerts/monitor", headers=k, json={"text": "x" * 400, "source_app": "WhatsApp", "sender": "Dana"})
    body = r.json()
    assert r.status_code == 200 and body["flagged"] is True and body["categories"] == ["insult"]
    a = db.query(Alert).one()
    assert len(a.message_text) == 280 and a.sender == "Dana" and a.categories == "insult"


def test_cooldown_and_severity3_bypass(client, monkeypatch):
    _, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult", severity=2))
    send = lambda: client.post("/alerts/monitor", headers=k, json={"text": "u r dumb", "source_app": "WhatsApp"})
    send(); send()
    assert len(client.pushes) == 1, "second medium alert within 5 min must not push"
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("threat", severity=3))
    send()
    assert len(client.pushes) == 2 and client.pushes[-1][0].startswith("URGENT")


def test_repeated_sender_escalates(client, monkeypatch):
    _, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult", severity=2))
    results = [client.post("/alerts/monitor", headers=k,
                           json={"text": f"loser {i}", "source_app": "Instagram", "sender": "Dana"}).json()
               for i in range(3)]
    assert [r["repeated"] for r in results] == [False, False, True]
    assert results[2]["severity"] == 3


def test_old_alert_endpoint_ignores_client_verdict(client, db):
    _, k = family_with_child(client)
    # stub says SAFE; the old app claims it is bullying - the server wins
    r = client.post("/alerts", headers=k, json={"message_text": "hi there", "prob_bully": 0.99,
                                                "is_bullying": True, "source_app": "WhatsApp"})
    assert r.status_code == 201 and r.json()["status"] == "ignored"
    assert db.query(Alert).count() == 0


def test_only_child_can_monitor(client):
    g, _ = family_with_child(client)
    assert client.post("/alerts/monitor", headers=g, json={"text": "x"}).status_code == 403


# ── guardian views ────────────────────────────────────────────────────────────

def test_get_alerts_shape(client, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("threat", "insult", severity=3))
    client.post("/alerts/monitor", headers=k, json={"text": "watch ur back", "source_app": "Snapchat", "sender": "Mike"})
    alerts = client.get("/alerts", headers=g).json()
    assert len(alerts) == 1
    a = alerts[0]
    for key in ("id", "prob_bully", "source_app", "message_text", "timestamp", "child_first_name",
                "categories", "severity", "sender", "repeated", "is_read"):
        assert key in a, key
    assert a["categories"] == ["threat", "insult"] and a["severity"] == 3 and a["sender"] == "Mike"
    assert a["child_first_name"] == "Kid" and a["repeated"] is False


def test_get_alerts_handles_pre_v2_rows(client, db):
    g, k = family_with_child(client)
    child = db.query(User).filter(User.role == "child").first()
    family_id = client.get("/family/members", headers=g).json()["family_id"]
    # an alert written by the old server: no categories / severity / repeated
    db.add(Alert(family_id=family_id, child_id=child.id, message_text="old", prob_bully=0.9,
                 is_bullying=True, categories=None, severity=None, repeated=None))
    db.commit()
    a = client.get("/alerts", headers=g).json()[0]
    assert a["categories"] == ["bullying"] and a["severity"] == 2 and a["repeated"] is False


def test_read_and_delete_scoped_to_own_family(client, db, monkeypatch):
    g1, k1 = family_with_child(client, prefix="a", child_id="123456789")
    g2, _ = family_with_child(client, prefix="b", child_id="987654321")
    monkeypatch.setattr(api.classifier, "classify", lambda t: verdict("insult"))
    client.post("/alerts/monitor", headers=k1, json={"text": "ugly", "source_app": "WhatsApp"})
    alert_id = client.get("/alerts", headers=g1).json()[0]["id"]
    assert client.put(f"/alerts/{alert_id}/read", headers=g2).status_code == 404
    assert client.delete(f"/alerts/{alert_id}", headers=g2).status_code == 404
    assert client.put(f"/alerts/{alert_id}/read", headers=g1).status_code == 200
    assert client.delete(f"/alerts/{alert_id}", headers=g1).status_code == 200
    assert db.query(Alert).count() == 0


# ── migration of an existing (v1) database ────────────────────────────────────

OLD_SCHEMA = """
CREATE TABLE users (id VARCHAR PRIMARY KEY, email VARCHAR UNIQUE NOT NULL, password_hash VARCHAR NOT NULL,
  role VARCHAR NOT NULL, first_name VARCHAR, last_name VARCHAR, id_number VARCHAR, fcm_token VARCHAR, created_at DATETIME);
CREATE TABLE families (id VARCHAR PRIMARY KEY, guardian_id VARCHAR NOT NULL, invite_code VARCHAR UNIQUE NOT NULL, created_at DATETIME);
CREATE TABLE registered_children (id VARCHAR PRIMARY KEY, family_id VARCHAR NOT NULL, first_name VARCHAR NOT NULL,
  last_name VARCHAR NOT NULL, id_number VARCHAR NOT NULL, linked_child_id VARCHAR);
CREATE TABLE family_members (id VARCHAR PRIMARY KEY, family_id VARCHAR NOT NULL, child_id VARCHAR NOT NULL);
CREATE TABLE alerts (id VARCHAR PRIMARY KEY, family_id VARCHAR NOT NULL, child_id VARCHAR NOT NULL,
  message_text VARCHAR NOT NULL, source_app VARCHAR, prob_bully FLOAT NOT NULL, is_bullying BOOLEAN NOT NULL,
  timestamp DATETIME, is_read BOOLEAN);
INSERT INTO users VALUES ('u1','old@example.com','x','child','Old','User','123456789',NULL,'2026-01-01 00:00:00');
INSERT INTO registered_children VALUES ('r1','f1','Old','User','123456789',NULL);
"""


def test_migration_of_old_database():
    tmp = Path(tempfile.mkdtemp(prefix="cbg-migrate-")) / "old.db"
    con = sqlite3.connect(tmp)
    con.executescript(OLD_SCHEMA)
    con.commit()
    con.close()
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{tmp.as_posix()}")
    # separate process: the app binds its database at import time
    code = "from fastapi.testclient import TestClient\nfrom api.main import app\nwith TestClient(app): pass\n"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True)

    con = sqlite3.connect(tmp)
    uid, ulast3 = con.execute("SELECT id_number, id_last3 FROM users").fetchone()
    rid, rlast3 = con.execute("SELECT id_number, id_last3 FROM registered_children").fetchone()
    alert_cols = {r[1] for r in con.execute("PRAGMA table_info(alerts)")}
    con.close()
    assert _hex64(uid) and ulast3 == "789"
    assert _hex64(rid) and rlast3 == "789" and uid == rid, "hashes must still match each other"
    assert {"categories", "severity", "sender", "sender_key", "repeated", "pushed"} <= alert_cols
