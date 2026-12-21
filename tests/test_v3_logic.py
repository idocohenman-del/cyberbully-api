"""Unit tests for the v3 feature logic: family policy, reports, explain, token helpers.

Pure Python: no FastAPI, SQLAlchemy or model needed.

    python -m pytest tests/test_v3_logic.py -q --noconftest
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api import policy as P  # noqa: E402
from api.crypto_util import client_ip, hash_token, new_code, new_token  # noqa: E402
from api.explain import confidence_word, explain_alert  # noqa: E402
from api.reports import build_digest, sender_stats, trend, wellbeing_report  # noqa: E402
from api.timeutil import as_utc, local_time, parse_iso  # noqa: E402

UTC = timezone.utc


def res(probs, flagged, severity):
    return {"prob_bully": max(probs.values(), default=0.0), "categories": probs,
            "flagged": flagged, "severity": severity}


def settings(**kw):
    return P.normalize_settings(kw, 30)


# ── settings validation ──────────────────────────────────────────────────────

def test_defaults_are_today_behaviour():
    s = P.default_settings(30)
    assert s["push_mode"] == "instant" and not s["quiet_hours"]["enabled"]
    assert s["monitored_apps"] == [] and all(v == "normal" for v in s["sensitivity"].values())


def test_partial_update_merges_over_base():
    base = settings(sensitivity={"insult": "low"}, push_mode="urgent_only")
    s = P.normalize_settings({"quiet_hours": {"enabled": True}}, 30, base=base)
    assert s["sensitivity"]["insult"] == "low" and s["push_mode"] == "urgent_only"
    assert s["quiet_hours"] == {"enabled": True, "start": "22:00", "end": "07:00"}


@pytest.mark.parametrize("bad", [
    {"sensitivity": {"self_harm": "off"}},          # safety: cannot be turned off
    {"sensitivity": {"threat": "off"}},
    {"sensitivity": {"nonsense": "low"}},
    {"sensitivity": {"insult": "extreme"}},
    {"push_mode": "never"},
    {"quiet_hours": {"start": "25:00"}},
    {"quiet_hours": {"end": "7"}},
    {"digest_hour": 24},
    {"digest_hour": True},
    {"retention_days": 0},
    {"retention_days": 31},                         # above the server's maximum
    {"monitored_apps": "WhatsApp"},
    {"monitored_apps": [""]},
    {"utc_offset_minutes": 2000},
])
def test_invalid_settings_rejected(bad):
    with pytest.raises(P.SettingsError):
        P.normalize_settings(bad, 30)


def test_urgent_only_forces_daily_digest():
    assert settings(push_mode="urgent_only", daily_digest=False)["daily_digest"] is True


def test_monitored_apps_deduplicated_case_insensitive():
    s = settings(monitored_apps=["WhatsApp", "whatsapp ", "Instagram"])
    assert s["monitored_apps"] == ["WhatsApp", "Instagram"]
    assert P.should_monitor_app("WHATSAPP", s) and not P.should_monitor_app("TikTok", s)
    assert not P.should_monitor_app(None, s)
    assert P.should_monitor_app("Anything", settings())        # empty list = all


def test_stored_settings_with_junk_are_cleaned():
    s = P.normalize_settings({}, 30, base={"sensitivity": {"insult": "weird", "zzz": "low"},
                                           "retention_days": 365, "unknown": 1})
    assert s["sensitivity"]["insult"] == "normal" and "zzz" not in s["sensitivity"]
    assert s["retention_days"] == 30 and "unknown" not in s


# ── policy: what becomes an alert ────────────────────────────────────────────

def test_normal_sensitivity_keeps_model_verdict():
    v = P.apply_policy(res({"insult": 0.9}, ["insult"], 2), settings())
    assert v["store"] and v["flagged"] == ["insult"] and v["severity"] == 2 and not v["borderline"]
    assert v["scores"] == {"insult": 0.9}


def test_off_drops_category_and_recomputes_severity():
    r = res({"insult": 0.9, "exclusion": 0.8}, ["insult", "exclusion"], 2)
    v = P.apply_policy(r, settings(sensitivity={"insult": "off"}))
    assert v["flagged"] == ["exclusion"] and v["severity"] == 2
    v = P.apply_policy(res({"insult": 0.9}, ["insult"], 2), settings(sensitivity={"insult": "off"}))
    assert not v["store"]


def test_low_needs_high_confidence():
    s = settings(sensitivity={"insult": "low"})
    assert not P.apply_policy(res({"insult": 0.7}, ["insult"], 2), s)["store"]
    assert P.apply_policy(res({"insult": 0.95}, ["insult"], 2), s)["store"]


def test_low_on_threat_keeps_confident_threats():
    s = settings(sensitivity={"threat": "low"})
    r = res({"threat": 0.6, "insult": 0.9}, ["threat", "insult"], 3)
    v = P.apply_policy(r, s)
    assert v["flagged"] == ["insult"] and v["severity"] == 2


def test_never_off_even_if_stored_off():
    # a hand-edited row must not switch off self-harm detection
    v = P.apply_policy(res({"self_harm": 0.9}, ["self_harm"], 3), {"sensitivity": {"self_harm": "off"}})
    assert v["store"] and v["severity"] == 3


def test_high_sensitivity_adds_borderline_severity1():
    s = settings(sensitivity={"exclusion": "high"})
    v = P.apply_policy(res({"exclusion": 0.45, "insult": 0.1}, [], 1), s)
    assert v["store"] and v["borderline"] and v["severity"] == 1 and v["flagged"] == ["exclusion"]
    assert not P.apply_policy(res({"exclusion": 0.45}, [], 1), settings())["store"]
    assert not P.apply_policy(res({"exclusion": 0.2}, [], 0), s)["store"]


def test_binary_model_category_supported():
    v = P.apply_policy(res({"bullying": 0.9}, ["bullying"], 2), settings())
    assert v["flagged"] == ["bullying"] and v["severity"] == 2


# ── policy: when to push ─────────────────────────────────────────────────────

def _at(h, m=0):
    """A UTC time that is h:m in Israel winter time (UTC+2)."""
    return datetime(2026, 12, 20, h, m, tzinfo=UTC) - timedelta(hours=2)


def test_quiet_hours_wrap_midnight():
    s = settings(quiet_hours={"enabled": True, "start": "22:00", "end": "07:00"}, timezone=None,
                 utc_offset_minutes=120)
    assert P.in_quiet_hours(_at(23), s) and P.in_quiet_hours(_at(3), s)
    assert not P.in_quiet_hours(_at(7), s) and not P.in_quiet_hours(_at(12), s)
    assert P.in_quiet_hours(_at(22), s)


def test_quiet_hours_same_day_and_disabled():
    s = settings(quiet_hours={"enabled": True, "start": "13:00", "end": "15:00"}, timezone=None)
    assert P.in_quiet_hours(_at(14), s) and not P.in_quiet_hours(_at(15), s)
    assert not P.in_quiet_hours(_at(14), settings(timezone=None))


def test_iana_timezone_used_when_available():
    s = settings(quiet_hours={"enabled": True, "start": "22:00", "end": "07:00"},
                 timezone="Asia/Jerusalem", utc_offset_minutes=0)
    assert P.in_quiet_hours(datetime(2026, 12, 20, 21, 0, tzinfo=UTC), s)   # 23:00 in Israel


def test_push_decisions():
    quiet = settings(quiet_hours={"enabled": True, "start": "00:00", "end": "23:59"}, timezone=None)
    now = _at(12)
    assert P.push_decision(3, False, quiet, now, recent_push=True) == "now"       # severity 3 always
    assert P.push_decision(2, False, quiet, now, False) == "deferred"
    assert P.push_decision(2, False, settings(), now, False) == "now"
    assert P.push_decision(2, False, settings(), now, True) == "cooldown"
    assert P.push_decision(2, False, settings(push_mode="urgent_only"), now, False) == "deferred"
    assert P.push_decision(3, False, settings(push_mode="urgent_only"), now, False) == "now"
    assert P.push_decision(1, True, settings(), now, False) == "deferred"        # borderline never pushes


def test_digest_due_once_a_day_after_hour():
    s = settings(daily_digest=True, digest_hour=19, timezone=None, utc_offset_minutes=120)
    assert not P.digest_due(_at(18, 59), s, None)
    assert P.digest_due(_at(19), s, None)
    assert not P.digest_due(_at(21), s, last_digest_at=_at(19, 5))
    assert P.digest_due(_at(19) + timedelta(days=1), s, last_digest_at=_at(19, 5))
    assert not P.digest_due(_at(20), settings(), None)                           # digest off


# ── reports ──────────────────────────────────────────────────────────────────

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def alert(child="k1", cats=("insult",), sev=2, days_ago=0.0, sender="dana", status="new", app="WhatsApp"):
    return {"child_id": child, "categories": list(cats), "severity": sev, "status": status,
            "timestamp": NOW - timedelta(days=days_ago), "source_app": app,
            "sender": sender.title() if sender else None, "sender_key": sender, "repeated": False}


def test_trend_words():
    assert trend(0, 0) == "steady" and trend(3, 0) == "new"
    assert trend(10, 5) == "up" and trend(2, 10) == "down" and trend(5, 5) == "steady"
    assert trend(6, 5) == "steady"


def test_digest_counts_without_text():
    d = build_digest([alert(), alert(cats=("threat",), sev=3), alert(child="k2", cats=("exclusion",))],
                     {"k1": "Noa", "k2": "Ari"})
    assert d["total"] == 3 and d["children"][0]["first_name"] == "Noa" and d["children"][0]["high"] == 1
    assert d["title"] == "Daily summary: 3 alerts" and "Noa: 2 alerts" in d["body"]
    assert build_digest([], {})["total"] == 0


def test_wellbeing_report_counts_and_trend():
    alerts = [alert(days_ago=d) for d in (0.1, 1, 2, 3, 4)] + [alert(days_ago=10)] \
        + [alert(cats=("threat",), sev=3, days_ago=1, sender="mike", status="false_positive")]
    checkins = [{"child_id": "k1", "initiator": "guardian", "response": "ok", "created_at": NOW - timedelta(days=1)},
                {"child_id": "k1", "initiator": "guardian", "response": None, "created_at": NOW - timedelta(days=2)},
                {"child_id": "k1", "initiator": "child", "response": "help", "created_at": NOW - timedelta(days=3)}]
    r = wellbeing_report(alerts, checkins, {"k1": "Noa"}, NOW - timedelta(days=7), NOW, 7,
                         None, 120)["children"][0]
    assert r["alerts_total"] == 6 and r["previous_period_total"] == 1 and r["trend"] == "up"
    assert r["by_category"] == {"insult": 5, "threat": 1} and r["by_severity"]["3"] == 1
    assert r["distinct_senders"] == 2 and r["repeat_senders"] == 1
    assert r["false_positives"] == 1 and r["help_requests"] == 1
    assert r["checkins_sent"] == 2 and r["checkins_answered"] == 1
    assert len(r["by_day"]) == 7 and sum(d["alerts"] for d in r["by_day"]) <= 6
    text = " ".join(r["summary"])
    assert "Noa received 6 flagged messages" in text and "asked for help" in text


def test_wellbeing_by_day_covers_today_and_partial_first_day():
    """BUG-REP-1: [now-7d, now) touches 8 local dates. Today must be in by_day, and an alert on
    the partial first day keeps that day (8 entries) so sum(by_day) == alerts_total."""
    start = NOW - timedelta(days=7)
    r = wellbeing_report([alert(days_ago=0.01)], [], {"k1": "Noa"}, start, NOW, 7)["children"][0]
    assert len(r["by_day"]) == 7 and r["by_day"][-1] == {"date": "2026-12-20", "alerts": 1}
    assert r["by_day"][0]["date"] == "2026-12-14"
    r = wellbeing_report([alert(days_ago=6.99), alert(days_ago=0.01)], [], {"k1": "Noa"},
                         start, NOW, 7)["children"][0]
    assert len(r["by_day"]) == 8 and r["by_day"][0] == {"date": "2026-12-13", "alerts": 1}
    assert sum(d["alerts"] for d in r["by_day"]) == r["alerts_total"] == 2
    # a local offset that moves "now" past midnight: today is the local date (Dec 21)
    r = wellbeing_report([alert(days_ago=0.01)], [], {"k1": "Noa"}, start, NOW + timedelta(hours=11),
                         7, None, 14 * 60)["children"][0]
    assert r["by_day"][-1]["date"] == "2026-12-21"


def test_wellbeing_report_quiet_week():
    r = wellbeing_report([], [], {"k1": "Noa"}, NOW - timedelta(days=7), NOW, 7)["children"][0]
    assert r["alerts_total"] == 0 and r["summary"][0].startswith("No harmful messages")


def test_sender_stats_trend_and_order():
    alerts = [alert(sender="dana", days_ago=d) for d in (0, 1, 2)] + [alert(sender="dana", days_ago=9)] \
        + [alert(sender="mike", cats=("threat",), sev=3, days_ago=8)] + [alert(sender=None)]
    s = sender_stats(alerts, NOW, {"k1": "Noa"})
    assert [x["sender"] for x in s] == ["Mike", "Dana"]          # highest severity first
    dana = s[1]
    assert dana["alerts"] == 4 and dana["last_7_days"] == 3 and dana["previous_7_days"] == 1
    assert dana["trend"] == "up" and dana["child_first_name"] == "Noa"


# ── explain ──────────────────────────────────────────────────────────────────

def test_explain_threat_repeated():
    e = explain_alert({"id": "a1", "categories": ["threat", "insult"], "scores": {"threat": 0.93, "insult": 0.71},
                       "severity": 3, "repeated": True, "sender": "Mike", "source_app": "Snapchat"})
    assert e["categories"][0]["category"] == "threat" and e["categories"][0]["confidence"] == "very likely"
    assert e["severity"]["label"] == "High risk"
    assert any("same sender" in r for r in e["severity"]["reasons"])
    assert e["headline"].startswith("A message from Mike on Snapchat looks like threat")
    assert e["suggestions"] and e["caveat"]


def test_explain_old_alert_without_scores():
    e = explain_alert({"categories": None, "scores": {}, "severity": None, "prob_bully": 0.88})
    assert e["categories"][0]["category"] == "bullying" and e["categories"][0]["score"] == 0.88
    assert e["severity"]["level"] == 2


def test_explain_borderline():
    e = explain_alert({"categories": ["exclusion"], "scores": {"exclusion": 0.45}, "severity": 1})
    assert "borderline" in e["severity"]["reasons"][0] and e["categories"][0]["confidence"] == "possible"
    assert confidence_word(0.75) == "likely"


def test_explain_never_contains_message_text():
    e = explain_alert({"categories": ["insult"], "scores": {}, "severity": 2,
                       "message_text": "SECRET-TEXT-123"})
    assert "SECRET-TEXT-123" not in repr(e)


# ── tokens, IPs, time ────────────────────────────────────────────────────────

def test_tokens_and_codes():
    t = new_token()
    assert len(t) >= 60 and hash_token(t) != t and len(hash_token(t)) == 64
    assert hash_token(t) == hash_token(t) and new_token() != t
    c = new_code(10)
    assert len(c) == 10 and not set(c) & set("0O1IL")


def test_client_ip():
    assert client_ip(None, "1.1.1.1") == "1.1.1.1"
    assert client_ip("6.6.6.6, 9.9.9.9", "10.0.0.1") == "6.6.6.6"               # legacy default
    assert client_ip("6.6.6.6, 9.9.9.9", "10.0.0.1", trusted_hops=1) == "9.9.9.9"  # spoof ignored
    assert client_ip("9.9.9.9", "10.0.0.1", trusted_hops=2) == "9.9.9.9"


def test_time_helpers():
    assert parse_iso("2026-12-20T10:00:00Z") == datetime(2026, 12, 20, 10, tzinfo=UTC)
    assert as_utc(datetime(2026, 1, 1)).tzinfo is UTC
    assert local_time(datetime(2026, 1, 1, 22, tzinfo=UTC), "No/Such_Zone", 120).hour == 0
