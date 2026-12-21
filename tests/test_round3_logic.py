"""Unit tests for Round 3 logic: device tokens + health, school hours / catch-up policy,
per-app risk insights, conversation coach, time-banded digest.

Pure Python: no FastAPI, SQLAlchemy or model needed.

    python -m pytest tests/test_round3_logic.py -q --noconftest
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api import coach as C  # noqa: E402
from api import devices as D  # noqa: E402
from api import insights as I  # noqa: E402
from api import policy as P  # noqa: E402
from api.reports import build_digest  # noqa: E402

UTC = timezone.utc
# 2026-12-21 is a Monday. Offset 0 so local time == UTC in these tests.
MON = datetime(2026, 12, 21, tzinfo=UTC)


def at(day=0, hour=12, minute=0):
    return MON + timedelta(days=day, hours=hour, minutes=minute)


def settings(**kw):
    kw.setdefault("timezone", None)
    kw.setdefault("utc_offset_minutes", 0)
    return P.normalize_settings(kw, 30)


# ── device tokens ────────────────────────────────────────────────────────────

def test_device_token_format_and_scopes():
    t = D.new_device_token()
    assert t.startswith("cbgd_") and D.is_device_token(t) and len(t) > 40
    assert D.new_device_token() != t
    assert not D.is_device_token("eyJhbGciOiJIUzI1NiJ9.x.y")          # a JWT
    assert not D.is_device_token("cbgd_short") and not D.is_device_token(None)
    s = ",".join(D.SCOPES)
    for scope in ("monitor", "heartbeat", "help", "config"):
        assert D.has_scope(s, scope)
    assert not D.has_scope(s, "alerts") and not D.has_scope("", "monitor")
    assert D.parse_scopes("monitor,evil,help") == {"monitor", "help"}


def hb(age_h=1.0, access=True, battery=True, queued=0, now=MON):
    return {"last_heartbeat_at": now - timedelta(hours=age_h), "notification_access": access,
            "listener_connected": True, "battery_exempt": battery, "queued": queued}


def test_protection_states():
    assert D.protection_state(None, MON)["state"] == "unknown"
    assert D.protection_state({"last_heartbeat_at": None}, MON)["protection_on"] is None
    on = D.protection_state(hb(), MON)
    assert on["state"] == "on" and on["protection_on"] and on["reasons"] == []
    att = D.protection_state(hb(battery=False), MON)
    assert att["state"] == "attention" and att["protection_on"]
    assert D.protection_state(hb(queued=25), MON)["state"] == "attention"
    off = D.protection_state(hb(access=False), MON)
    assert off["state"] == "off" and off["protection_on"] is False
    silent = D.protection_state(hb(age_h=20), MON)
    assert silent["state"] == "silent" and "20 hours" in silent["reasons"][0]
    assert D.protection_state(hb(age_h=20, access=False), MON)["state"] == "off"   # off wins


def test_health_push_once_per_problem():
    last = MON - timedelta(hours=30)
    assert D.health_push("off", None, MON, MON) == "off"
    assert D.health_push("off", "off", MON, MON) is None                       # already told
    assert D.health_push("silent", None, MON - timedelta(hours=20), MON) is None   # not a full day yet
    assert D.health_push("silent", None, last, MON) == "silent"
    assert D.health_push("silent", "off", last, MON) == "silent"               # a different problem
    assert D.health_push("on", None, MON, MON) is None
    assert D.health_push("attention", None, MON, MON) is None                  # never pushes


def test_clamp_posted_at():
    assert D.clamp_posted_at(None, MON) == MON
    assert D.clamp_posted_at(MON - timedelta(hours=3), MON) == MON - timedelta(hours=3)
    assert D.clamp_posted_at(MON + timedelta(hours=2), MON) == MON          # phone clock ahead
    assert D.clamp_posted_at(MON + timedelta(minutes=2), MON) == MON        # small skew: never future
    assert D.clamp_posted_at(MON - timedelta(days=3), MON) == MON           # older than the queue TTL
    naive = datetime(2026, 12, 21, 9, 0)
    assert D.clamp_posted_at(naive, MON + timedelta(hours=10)) == MON + timedelta(hours=9)


# ── school hours, hold window, catch-up ─────────────────────────────────────

def test_school_hours_defaults_and_validation():
    s = settings()
    assert s["school_hours"] == {"enabled": False, "days": [0, 1, 2, 3, 6], "start": "08:00",
                                 "end": "14:00", "hold_pushes": False}
    assert s["catchup_push"] is True and s["health_alerts"] is True
    s2 = settings(school_hours={"enabled": True, "days": [0, 0, 2], "hold_pushes": 1})
    assert s2["school_hours"]["days"] == [0, 2] and s2["school_hours"]["hold_pushes"] is True
    for bad in ({"days": []}, {"days": [7]}, {"days": [True]}, {"days": "Mon"}, {"start": "8:00"},
                {"start": "15:00", "end": "14:00"}):
        with pytest.raises(P.SettingsError):
            settings(school_hours=bad)
    with pytest.raises(P.SettingsError):
        settings(school_hours="yes")


def test_stored_junk_school_hours_falls_back():
    s = P.normalize_settings({}, 30, base={"school_hours": {"start": "nonsense", "enabled": True}})
    assert s["school_hours"]["start"] == "08:00" and s["school_hours"]["enabled"] is False


def test_partial_school_hours_update_keeps_rest():
    base = settings(school_hours={"enabled": True, "start": "07:45"})
    s = P.normalize_settings({"school_hours": {"hold_pushes": True}}, 30, base=base)
    assert s["school_hours"]["start"] == "07:45" and s["school_hours"]["enabled"] and \
        s["school_hours"]["hold_pushes"]


def test_in_school_hours_by_day_and_time():
    s = settings(school_hours={"enabled": True, "days": [0, 1, 2, 3, 6]})
    assert P.in_school_hours(at(0, 9), s)                 # Monday 09:00
    assert not P.in_school_hours(at(0, 14), s)            # end is exclusive
    assert not P.in_school_hours(at(0, 7, 59), s)
    assert not P.in_school_hours(at(4, 9), s)             # Friday is not in days
    assert P.in_school_hours(at(6, 9), s)                 # Sunday
    assert not P.in_school_hours(at(0, 9), settings())    # disabled


def test_hold_reason_and_push_decision_with_school_hours():
    watch_only = settings(school_hours={"enabled": True})                  # hold_pushes off
    assert P.hold_reason(at(0, 9), watch_only) is None
    assert P.push_decision(2, False, watch_only, at(0, 9), False) == "now"
    hold = settings(school_hours={"enabled": True, "hold_pushes": True})
    assert P.hold_reason(at(0, 9), hold) == "school_hours"
    assert P.push_decision(2, False, hold, at(0, 9), False) == "deferred"
    assert P.push_decision(3, False, hold, at(0, 9), False) == "now"      # severity 3 is never held
    assert P.push_decision(2, False, hold, at(0, 15), False) == "now"
    q = settings(quiet_hours={"enabled": True, "start": "22:00", "end": "07:00"})
    assert P.hold_reason(at(0, 23), q) == "quiet_hours"


def test_catchup_due():
    q = settings(quiet_hours={"enabled": True, "start": "22:00", "end": "07:00"})
    assert not P.catchup_due(at(0, 23), q)                # still quiet
    assert P.catchup_due(at(1, 7, 10), q)                 # quiet hours just ended
    assert not P.catchup_due(at(1, 8), settings(push_mode="urgent_only"))   # relies on the digest
    assert not P.catchup_due(at(1, 8), settings(catchup_push=False))


# ── insights ─────────────────────────────────────────────────────────────────

def al(ts, app="Instagram", cats=("insult",), sev=2, status="new"):
    return {"timestamp": ts, "source_app": app, "categories": list(cats), "severity": sev, "status": status}


def test_band_of():
    s = settings()
    assert [I.band_of(at(0, h), s) for h in (3, 7, 13, 19, 23)] == \
        ["night", "morning", "afternoon", "evening", "late"]
    sh = settings(school_hours={"enabled": True})
    assert I.band_of(at(0, 9), sh) == "school" and I.band_of(at(4, 9), sh) == "morning"   # Friday
    il = settings(timezone=None, utc_offset_minutes=120)
    assert I.band_of(at(0, 21), il) == "late"             # 23:00 local


def test_insights_most_alerts_from_instagram_late():
    rows = [al(at(d, 23)) for d in range(4)] + [al(at(0, 15), app="WhatsApp")]
    r = I.risk_insights(rows, settings(), 30)
    assert r["total"] == 5 and r["apps"][0]["app"] == "Instagram"
    assert r["apps"][0]["share"] == 80 and r["apps"][0]["peak_band"] == "late"
    assert r["apps"][0]["late_share"] == 100 and r["late_share"] == 80
    assert r["insights"][0].startswith("Most alerts come from Instagram, mostly after 22:00")
    assert any("phone-free" in line for line in r["insights"])
    assert sum(r["by_hour"]) == 5 and r["by_hour"][23] == 4
    assert r["heatmap"]["counts"][0][I.BANDS.index("late")] == 1          # Monday late


def test_insights_ignore_false_alarms_and_small_numbers():
    assert I.risk_insights([], settings())["insights"][0].startswith("No harmful")
    r = I.risk_insights([al(at(0, 9)), al(at(0, 10), status="false_positive")], settings())
    assert r["total"] == 1 and "not enough" in r["insights"][0]


def test_insights_school_and_spread():
    sh = settings(school_hours={"enabled": True})
    rows = [al(at(d, 10), app=a) for d, a in ((0, "Instagram"), (1, "WhatsApp"), (2, "TikTok"),
                                             (3, "Snapchat"))]
    r = I.risk_insights(rows, sh)
    assert "spread across apps" in r["insights"][0]
    assert r["school_share"] == 100 and any("school" in line for line in r["insights"])
    assert [b["band"] for b in r["bands"]].count("school") == 1
    assert "school" not in [b["band"] for b in I.risk_insights(rows, settings())["bands"]]


def test_insights_never_contain_text_or_senders():
    rows = [dict(al(at(0, 23)), sender="Bully Name", message_text="SECRET TEXT") for _ in range(4)]
    blob = repr(I.risk_insights(rows, settings()))
    assert "SECRET" not in blob and "Bully" not in blob


# ── coach ────────────────────────────────────────────────────────────────────

def test_coach_age_bands_change_openers():
    young = C.coach(["insult"], 2, False, "8-10", "Instagram")
    teen = C.coach(["insult"], 2, False, "14-17", "Instagram")
    assert young["age_band"] == "8-10" and teen["age_band"] == "14-17"
    assert young["openers"] != teen["openers"] and young["tone"] != teen["tone"]
    assert not young["urgent"] and young["urgent_note"] is None
    assert C.coach(["insult"], age_band="weird")["age_band"] == C.DEFAULT_AGE_BAND


def test_coach_urgent_categories():
    sh = C.coach(["self_harm"], 3)
    assert sh["urgent"] and "emergency" in sh["urgent_note"]
    assert any(r["contact"] == "100" for r in sh["resources"])
    th = C.coach(["threat", "insult"], 3, True, "11-13")
    assert th["urgent"] and "police" in th["urgent_note"].lower()
    assert C.REPEATED_STEP in th["next_steps"]
    assert len(th["openers"]) <= 4 and len(set(th["openers"])) == len(th["openers"])


def test_coach_unknown_category_and_app_placeholder():
    c = C.coach(["something_new"], 2, source_app=None)
    assert c["categories"] == ["bullying"] and c["openers"]
    assert all("{app}" not in o for o in C.coach(["insult"], age_band="11-13")["openers"])


def test_coach_every_category_has_every_band():
    for cat, bands in C.OPENERS.items():
        assert set(bands) == set(C.AGE_BANDS), cat
        assert cat in C.LISTEN_FOR and cat in C.NEXT_STEPS


# ── digest with time bands ───────────────────────────────────────────────────

def test_digest_mentions_school_and_late():
    sh = settings(school_hours={"enabled": True})
    rows = [{"child_id": "k", "categories": ["insult"], "severity": 2, "status": "new", "timestamp": t}
            for t in (at(0, 9), at(0, 10), at(0, 23))]
    d = build_digest(rows, {"k": "Noa"}, sh)
    assert d["by_band"] == {"school": 2, "late": 1}
    assert "2 during school hours, 1 after 22:00" in d["body"]
    old = build_digest(rows, {"k": "Noa"})                 # old call: unchanged body
    assert "school" not in old["body"] and old["by_band"] == {}
