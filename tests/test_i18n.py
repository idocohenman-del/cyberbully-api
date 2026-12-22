"""Hebrew support (api/i18n.py): templates, Accept-Language, per-user push language,
translated endpoints and the users.language migration."""
import ast
import os
import re
import sqlite3
import string
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import api.classifier
from api import i18n
from api.i18n import HE, lang_from_header, normalize, t
from api.models import Alert, User
from conftest import HAVE_STACK, ROOT, family_with_child, register, verdict

HEB = re.compile("[\u0590-\u05FF]")


def _fields(s: str) -> list:
    return sorted(f for _, f, _, _ in string.Formatter().parse(s) if f is not None)


# ── t() and the dictionary ───────────────────────────────────────────────────

def test_t_picks_hebrew_falls_back_and_formats():
    assert t("he", "Daily summary") == "סיכום יומי"
    assert t("en", "Daily summary") == "Daily summary"
    assert t(None, "Daily summary") == "Daily summary"
    assert t("he", "Not in the dictionary {x}", x=1) == "Not in the dictionary 1"      # fallback English
    assert t("he", "{name}: {n} alerts", name="נועה", n=3) == "נועה: 3 התראות"
    assert t("en", "{name}: {n} alerts", name="Noa", n=3) == "Noa: 3 alerts"
    assert t("he", "I've heard {app} can get pretty harsh. Is it ever like that for you?").count("{app}") == 1


def test_every_hebrew_value_keeps_exactly_the_placeholders_of_its_key():
    bad = {k: v for k, v in HE.items() if _fields(k) != _fields(v)}
    assert bad == {}
    assert all(v.strip() and HEB.search(v) for v in HE.values())


def test_every_literal_template_in_the_code_has_hebrew():
    """Each string literal passed to t(lang, ...) in api/ is a key of HE."""
    missing = []
    for f in sorted((ROOT / "api").rglob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "t" and len(node.args) >= 2:
                keys = {id(x.slice) for x in ast.walk(node.args[1]) if isinstance(x, ast.Subscript)}
                for sub in ast.walk(node.args[1]):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and sub.value \
                            and id(sub) not in keys and sub.value not in HE:
                        missing.append(f"{f.name}: {sub.value}")
    assert missing == []


def test_constant_text_tables_have_hebrew():
    from api import coach, explain, insights, reports
    from api.routers import alerts, checkins
    texts = list(explain.DESCRIPTIONS.values()) + list(explain.SUGGESTIONS.values()) + [explain.CAVEAT]
    texts += list(coach.TONE.values()) + coach.BEFORE + coach.AVOID + coach.NOT_READY
    texts += [coach.REPEATED_STEP, coach.PRIVACY]
    texts += [o for bands in coach.OPENERS.values() for lines in bands.values() for o in lines]
    texts += [x for d in (coach.LISTEN_FOR, coach.NEXT_STEPS) for lines in d.values() for x in lines]
    texts += [r[k] for r in coach.RESOURCES for k in ("name", "when")]
    texts += list(insights.BAND_LABELS.values()) + list(reports.LABELS.values()) + list(alerts.LABELS.values())
    texts += [x["text"] for x in checkins.TEMPLATES]
    assert [x for x in texts if x not in HE] == []


def test_category_names():
    assert i18n.category_name("he", "self_harm") == "פגיעה עצמית"
    assert i18n.category_name("he", "identity_hate") == "שנאה על רקע זהות"
    assert i18n.category_name("en", "self_harm") == "self harm"
    assert i18n.category_name("he", "new_category") == "new category"


@pytest.mark.parametrize("header,lang", [
    (None, "en"), ("", "en"), ("he-IL,he;q=0.9,en;q=0.8", "he"), ("he", "he"), ("iw", "he"),
    ("iw-IL", "he"), ("en-US", "en"), ("en-US,en;q=0.9,he;q=0.8", "en"), ("fr", "en"),
    ("fr-FR,he;q=0.5", "he"), ("*", "en"), ("HE-il", "he"),
])
def test_lang_from_header(header, lang):
    assert lang_from_header(header) == lang


def test_normalize():
    assert [normalize(x) for x in ("he", "he-IL", "iw", "HE_il", "en", "en-GB", "fr", None, 5, "")] == \
        ["he", "he", "he", "he", "en", "en", "en", "en", "en", "en"]


# ── pure functions in Hebrew (every text field has Hebrew in it) ──────────────

def _all_hebrew(strings):
    bad = [s for s in strings if not HEB.search(s)]
    assert bad == [], bad


def test_explain_and_coach_are_fully_hebrew():
    from api.coach import AGE_BANDS, OPENERS, coach
    from api.explain import explain_alert
    for cat in OPENERS:
        for sev in (1, 2, 3):
            e = explain_alert({"categories": [cat], "scores": {cat: 0.8}, "severity": sev, "repeated": True,
                               "source_app": "WhatsApp", "sender": "Dan"}, "he")
            _all_hebrew([e["headline"], e["caveat"], e["severity"]["label"], *e["severity"]["reasons"],
                         *e["suggestions"], *[c["description"] for c in e["categories"]],
                         *[c["confidence"] for c in e["categories"]]])
            assert e["categories"][0]["category"] == cat                   # keys stay English
        for band in AGE_BANDS:
            c = coach([cat], 3, True, band, "Instagram", lang="he")
            texts = [c["tone"], c["privacy"], *c["before_you_start"], *c["openers"], *c["listen_for"],
                     *c["avoid"], *c["next_steps"], *c["if_not_ready"],
                     *[r["name"] for r in c["resources"]], *[r["when"] for r in c["resources"]]]
            _all_hebrew(texts + ([c["urgent_note"]] if c["urgent_note"] else []))
            assert "{app}" not in " ".join(c["openers"])
    e = explain_alert({"categories": ["insult"], "severity": 2, "prob_bully": 0.95}, "he")
    assert e["headline"] == "הודעה ב-אפליקציית הודעות נראית כמו עלבון (סביר מאוד)."
    # English default unchanged
    assert explain_alert({"categories": ["insult"], "severity": 2, "prob_bully": 0.95})["headline"] == \
        "A message on a messaging app looks like insult (very likely)."


def test_reports_insights_and_protection_are_hebrew():
    from api.devices import protection_state
    from api.insights import risk_insights
    from api.reports import build_digest, wellbeing_report
    now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    alerts = [{"child_id": "k1", "categories": ["insult"], "severity": 3, "timestamp": now - timedelta(hours=h),
               "source_app": "Instagram", "sender_key": "x", "status": "false_positive" if h == 1 else "new"}
              for h in (1, 2, 3, 26, 30)]
    d = build_digest(alerts, {"k1": "נועה"}, {"timezone": None, "utc_offset_minutes": 0}, "he")
    _all_hebrew([d["title"], d["body"], *d["band_labels"].values()])
    assert d["title"] == "סיכום יומי: 5 התראות"
    assert build_digest(alerts[:1], {}, lang="he")["title"] == "סיכום יומי: התראה אחת"
    assert build_digest([], {}, lang="he")["body"] == "אין התראות היום."
    assert build_digest(alerts[:1], {})["children"][0]["first_name"] == "Your child"
    assert build_digest(alerts[:1], {}, lang="he")["children"][0]["first_name"] == "הילד/ה שלכם"

    checkins = [{"child_id": "k1", "initiator": "guardian", "response": "help", "created_at": now - timedelta(hours=2)}]
    r = wellbeing_report(alerts, checkins, {"k1": "נועה"}, now - timedelta(days=7), now, 7, lang="he")
    _all_hebrew(r["children"][0]["summary"])
    assert r["children"][0]["summary"][0].startswith("נועה קיבל/ה 5 הודעות שסומנו השבוע")

    ins = risk_insights([{**a, "status": "new"} for a in alerts], {"timezone": None, "utc_offset_minutes": 0},
                        30, lang="he")
    _all_hebrew(ins["insights"] + [b["label"] for b in ins["bands"]])
    _all_hebrew(risk_insights([], {}, lang="he")["insights"])
    _all_hebrew(risk_insights(alerts[:1], {}, lang="he")["insights"])
    assert risk_insights(alerts[1:2], {})["insights"] == ["Only 1 alert in this period: not enough to see a pattern."]

    hb = {"last_heartbeat_at": now - timedelta(hours=20), "notification_access": True,
          "listener_connected": False, "battery_exempt": False, "queued": 30}
    for x in (None, hb, {**hb, "last_heartbeat_at": now}, {**hb, "notification_access": False}):
        p = protection_state(x, now, "he")
        _all_hebrew(p["reasons"])
        assert len(p["reason_codes"]) == len(p["reasons"])
    p = protection_state({**hb, "last_heartbeat_at": now}, now)
    assert p["reason_codes"] == ["listener_paused", "battery_optimized", "queue_backlog"]
    assert "listener" in p["reasons"][0]          # the English text the app matches today is unchanged


def test_alert_push_text():
    from api.routers.alerts import alert_push_text
    assert alert_push_text("en", "Kid", ["insult", "threat"], 3, True, "WhatsApp") == \
        ("URGENT: Cyberbullying alert", "Kid received insults and a threat (repeatedly) on WhatsApp")
    assert alert_push_text("en", None, ["insult"], 2, False, None) == \
        ("Cyberbullying alert", "Your child received insults on an app")
    assert alert_push_text("he", "נועה", ["insult", "threat"], 3, True, "WhatsApp") == \
        ("דחוף: התראה על בריונות ברשת", "נועה קיבל/ה עלבונות ואיום (שוב ושוב) ב-WhatsApp")
    assert alert_push_text("he", None, ["exclusion"], 2, False, "Instagram")[1] == \
        "הילד/ה שלכם קיבל/ה הדרה ב-Instagram"


# ── HTTP: Accept-Language, stored push language ──────────────────────────────

HE_H = {"Accept-Language": "he-IL,he;q=0.9,en;q=0.8"}


def test_fcm_token_stores_language_from_body_then_header(client, db):
    g = register(client, "g@example.com", "guardian", "111111111", "Parent")
    r = client.put("/auth/fcm-token", headers=g, json={"fcm_token": "tok"})
    assert r.status_code == 200 and r.json()["status"] == "updated"
    assert db.query(User).one().language is None                       # nothing sent: unchanged
    assert client.put("/auth/fcm-token", headers=g, json={"fcm_token": "tok", "language": "he-IL"}).json()["language"] == "he"
    db.expire_all()
    assert db.query(User).one().language == "he"
    client.put("/auth/fcm-token", headers={**g, "Accept-Language": "en-US"}, json={"fcm_token": "tok"})
    db.expire_all()
    assert db.query(User).one().language == "en"
    client.put("/auth/fcm-token", headers={**g, **HE_H}, json={"fcm_token": "tok"})
    db.expire_all()
    assert db.query(User).one().language == "he"
    # body wins over the header; junk = English
    client.put("/auth/fcm-token", headers={**g, **HE_H}, json={"fcm_token": "tok", "language": "fr"})
    db.expire_all()
    assert db.query(User).one().language == "en"
    assert client.put("/auth/fcm-token", headers=g, json={"fcm_token": "tok", "language": "x" * 17}).status_code == 422


def test_login_with_accept_language_sets_push_language(client, db):
    register(client, "g@example.com", "guardian", "111111111", "Parent")
    assert client.post("/auth/login", json={"email": "g@example.com", "password": "password123"}).status_code == 200
    assert db.query(User).one().language is None
    client.post("/auth/login", headers=HE_H, json={"email": "g@example.com", "password": "password123"})
    db.expire_all()
    assert db.query(User).one().language == "he"


def _co_guardian(client, g, email, token, language=None, headers=None):
    inv = client.post("/family/guardians/invite", headers=g).json()
    g2 = register(client, email, "guardian", "222222222", "Dad")
    body = {"fcm_token": token} | ({"language": language} if language else {})
    client.put("/auth/fcm-token", headers={**g2, **(headers or {})}, json=body)
    assert client.post("/family/guardians/join", headers=g2, json={"code": inv["code"]}).status_code == 200
    return g2


def test_each_guardian_gets_the_alert_push_in_their_language(client, monkeypatch):
    g, k = family_with_child(client)                       # owner: no language -> English
    _co_guardian(client, g, "dad@example.com", "dad-device", language="he")
    monkeypatch.setattr(api.classifier, "classify", lambda text: verdict("threat", severity=3))
    r = client.post("/alerts/monitor", headers=k, json={"text": "x", "source_app": "WhatsApp"})
    assert r.status_code == 200 and r.json()["flagged"]
    by_tok = dict(zip([tok for tok, _ in client.pushes_to], client.pushes))
    assert by_tok["guardian-device"] == ("URGENT: Cyberbullying alert", "Kid received a threat on WhatsApp")
    assert by_tok["dad-device"] == ("דחוף: התראה על בריונות ברשת", "Kid קיבל/ה איום ב-WhatsApp")


def test_help_and_test_alert_pushes_follow_guardian_language(client, db):
    g, k = family_with_child(client)
    client.put("/auth/fcm-token", headers=g, json={"fcm_token": "guardian-device", "language": "he"})
    client.post("/checkins/help", headers=k, json={"kind": "help"})
    assert client.pushes[-1] == ("דחוף: Kid צריך/ה עזרה", 'נלחץ הכפתור "אני צריך/ה עזרה". כדאי לפתוח את האפליקציה.')
    r = client.post("/alerts/test", headers={**k, **HE_H})
    assert r.status_code == 201
    assert client.pushes[-1] == ("התראת בדיקה", "הטלפון של Kid: ההגנה מחוברת. זו הייתה רק בדיקה.")
    assert db.query(Alert).one().message_text.startswith("בדיקה: Kid")


def test_checkin_push_to_child_uses_child_language(client, db):
    g, k = family_with_child(client)
    client.put("/auth/fcm-token", headers=k, json={"fcm_token": "kid-device", "language": "he"})
    child_id = db.query(User).filter(User.role == "child").one().id
    tpl = client.get("/checkins/templates", headers={**g, **HE_H}).json()
    _all_hebrew([x["text"] for x in tpl])
    assert client.get("/checkins/templates", headers=g).json()[0]["text"] == \
        "Just thinking of you. How is your day going?"
    client.post("/checkins", headers={**g, **HE_H}, json={"child_id": child_id, "template_id": tpl[0]["id"]})
    assert client.pushes_to[-1] == ("kid-device", "Parent שואל/ת מה שלומך")
    assert client.get("/checkins/pending", headers=k).json()[0]["message"] == tpl[0]["text"]


def test_daily_digest_push_per_language(client, db, monkeypatch):
    from api.jobs import send_due_digests
    g, k = family_with_child(client)
    _co_guardian(client, g, "dad@example.com", "dad-device", headers=HE_H)     # language from the header
    client.put("/family/settings", headers=g, json={"daily_digest": True, "digest_hour": 0,
                                                    "timezone": None, "utc_offset_minutes": 0})
    monkeypatch.setattr(api.classifier, "classify", lambda text: verdict("insult", severity=2))
    client.post("/alerts/monitor", headers=k, json={"text": "x", "source_app": "WhatsApp"})
    client.pushes.clear()
    client.pushes_to.clear()
    assert send_due_digests(db, datetime.now(timezone.utc) + timedelta(seconds=5)) == 1
    titles = dict(client.pushes_to)
    assert titles == {"guardian-device": "Daily summary: 1 alert", "dad-device": "סיכום יומי: התראה אחת"}


def test_explain_and_coach_endpoints_follow_accept_language(client, monkeypatch):
    g, k = family_with_child(client)
    monkeypatch.setattr(api.classifier, "classify", lambda text: verdict("insult", severity=2))
    aid = client.post("/alerts/monitor", headers=k, json={"text": "x", "source_app": "WhatsApp"}).json()["alert_id"]
    en = client.get(f"/alerts/{aid}/explain", headers=g).json()
    he = client.get(f"/alerts/{aid}/explain", headers={**g, **HE_H}).json()
    assert en["headline"] == "A message on WhatsApp looks like insult (very likely)."
    assert he["headline"] == "הודעה ב-WhatsApp נראית כמו עלבון (סביר מאוד)."
    assert he["categories"][0]["category"] == "insult" and he["severity"]["label"] == "סיכון בינוני"
    c_en = client.get(f"/alerts/{aid}/coach?age_band=8-10", headers=g).json()
    c_he = client.get(f"/alerts/{aid}/coach?age_band=8-10", headers={**g, **HE_H}).json()
    assert not HEB.search(c_en["tone"]) and HEB.search(c_he["tone"])
    _all_hebrew(c_he["openers"])
    assert client.get("/alerts/digest", headers={**g, **HE_H}).json()["title"] == "סיכום יומי: התראה אחת"
    _all_hebrew(client.get("/reports/wellbeing", headers={**g, **HE_H}).json()["children"][0]["summary"])
    _all_hebrew(client.get("/reports/insights", headers={**g, **HE_H}).json()["insights"])
    m = client.get("/family/members", headers={**g, **HE_H}).json()["children"][0]
    assert m["protection_reasons"] == ["הטלפון עדיין לא דיווח."] and m["protection_reason_codes"] == ["not_reported"]


# ── migration ────────────────────────────────────────────────────────────────

def test_language_column_is_in_the_startup_migration():
    from api.main import _NEW_COLUMNS
    assert ("language", "VARCHAR") in _NEW_COLUMNS["users"]
    assert hasattr(User, "language")


@pytest.mark.skipif(not HAVE_STACK, reason="starts the real app on a real SQLite file: needs the real packages")
def test_migration_adds_language_to_an_existing_db():
    tmp = Path(tempfile.mkdtemp(prefix="cbg-migrate-lang-")) / "old.db"
    con = sqlite3.connect(tmp)
    con.executescript("""
CREATE TABLE users (id VARCHAR PRIMARY KEY, email VARCHAR UNIQUE NOT NULL, password_hash VARCHAR NOT NULL,
  role VARCHAR NOT NULL, first_name VARCHAR, last_name VARCHAR, id_number VARCHAR, fcm_token VARCHAR,
  created_at DATETIME);
INSERT INTO users VALUES ('u1','old@example.com','x','guardian','Old','User',NULL,'tok','2026-01-01 00:00:00');
""")
    con.commit()
    con.close()
    env = dict(os.environ, DATABASE_URL=f"sqlite:///{tmp.as_posix()}", BACKGROUND_JOBS="0")
    code = "from fastapi.testclient import TestClient\nfrom api.main import app\nwith TestClient(app): pass\n"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True)
    con = sqlite3.connect(tmp)
    cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
    row = con.execute("SELECT email, fcm_token, language FROM users").fetchone()
    con.close()
    assert "language" in cols
    assert row == ("old@example.com", "tok", None)          # existing data kept, language NULL = English
