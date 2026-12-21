"""POST /alerts/monitor and the alert routes: the server decides, only flagged messages are
stored (trimmed to 280 chars), retention purge, repeat-sender escalation, pushes, workflow,
filters, plus privacy checks (message text never in logs, pushes or summaries)."""
import json
import logging
from datetime import datetime, timedelta, timezone

import pytest

import api.classifier
from api import jobs, retention
from api.models import Alert, AuditLog, CheckIn, Family, ModelFeedback, RefreshToken
from api.routers import alerts, classify, family_admin
from api.schemas import AlertCreateRequest, AlertStatusUpdate, ClassifyRequest, MonitorRequest
from directlib import SAFE, family_with_child, monitor, register, verdict

NOW = lambda: datetime.now(timezone.utc)   # noqa: E731
INSULT = lambda t: verdict("insult", severity=2)   # noqa: E731
THREAT = lambda t: verdict("threat", severity=3)   # noqa: E731


def _settings(srv, tok, **kw):
    return srv.call(family_admin.update_settings, tok, body=kw)


# ── the server decides ───────────────────────────────────────────────────────

def test_safe_message_is_not_stored_anywhere(srv):
    a = family_with_child(srv)
    out = monitor(srv, a["k"], "SAFE-SECRET see you at practice")
    assert out == {"flagged": False, "severity": 0}
    assert srv.count(Alert) == 0
    assert not any("SAFE-SECRET" in v for v in srv.all_stored_values())
    assert srv.pushes == []


def test_flagged_message_stored_trimmed_to_280(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    text = "x" * 279 + "€" + "TAIL-NEVER-STORED" * 100
    out = monitor(srv, a["k"], text, sender="Dana")
    row = srv.rows(Alert)[0]
    assert out["flagged"] and out["alert_id"] == row.id
    assert row.message_text == text[:280] and len(row.message_text) == 280
    assert "TAIL-NEVER-STORED" not in row.message_text
    assert row.is_bullying and row.categories == "insult" and row.severity == 2
    assert json.loads(row.scores) == {"insult": 0.95}


def test_message_of_exactly_280_kept_whole(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    monitor(srv, a["k"], "y" * 280)
    assert srv.rows(Alert)[0].message_text == "y" * 280


def test_old_endpoint_ignores_client_verdict(srv):
    a = family_with_child(srv)
    out = srv.call(alerts.create_alert, a["k"], body=AlertCreateRequest(
        message_text="the phone says bullying", source_app="WhatsApp", prob_bully=0.99, is_bullying=True))
    assert out == {"alert_id": None, "status": "ignored"} and srv.count(Alert) == 0
    srv.classify_with(INSULT)
    out = srv.call(alerts.create_alert, a["k"], body=AlertCreateRequest(
        message_text="the phone says safe", source_app="WhatsApp", prob_bully=0.0, is_bullying=False))
    assert out["status"] == "created" and srv.count(Alert) == 1


def test_only_linked_children_can_monitor(srv):
    a = family_with_child(srv)
    assert srv.fail(alerts.monitor, a["g"], body=MonitorRequest(text="x"))[0] == 403
    lone = register(srv, "lone@example.com", "child").access_token
    code, detail = srv.fail(alerts.monitor, lone, body=MonitorRequest(text="x"))
    assert code == 400 and "family" in detail       # the Android pipeline maps 400 to "not linked"


def test_model_missing_is_503_not_500(srv):
    a = family_with_child(srv)

    def boom(t):
        raise api.classifier.ModelUnavailable("No model")
    srv.classify_with(boom)
    assert srv.fail(alerts.monitor, a["k"], body=MonitorRequest(text="hi"))[0] == 503
    assert srv.count(Alert) == 0


def test_unmonitored_app_is_never_classified(srv):
    a = family_with_child(srv)
    _settings(srv, a["g"], monitored_apps=["WhatsApp"])
    seen = []
    srv.classify_with(lambda t: seen.append(t) or INSULT(t))
    assert monitor(srv, a["k"], "hello", app="Instagram")["skipped"] == "app_not_monitored"
    assert monitor(srv, a["k"], "hello", app=None).get("skipped") == "app_not_monitored"
    assert seen == [] and srv.count(Alert) == 0
    assert monitor(srv, a["k"], "hello", app="whatsapp")["flagged"]       # case-insensitive


def test_sensitivity_off_low_high(srv):
    a = family_with_child(srv)
    _settings(srv, a["g"], sensitivity={"insult": "off"})
    srv.classify_with(INSULT)
    assert monitor(srv, a["k"], "dumb")["flagged"] is False
    _settings(srv, a["g"], sensitivity={"insult": "low"})
    srv.classify_with(lambda t: verdict("insult", prob=0.7))
    assert monitor(srv, a["k"], "dumb")["flagged"] is False
    _settings(srv, a["g"], sensitivity={"insult": "high"})
    srv.classify_with(lambda t: {"prob_bully": 0.45, "categories": {"insult": 0.45}, "flagged": [], "severity": 1})
    out = monitor(srv, a["k"], "borderline", sender="Dana")
    assert out["flagged"] and out["severity"] == 1 and out["notified"] == "deferred"
    assert srv.pushes == []
    with pytest.raises(Exception):
        _settings(srv, a["g"], sensitivity={"threat": "off"})


# ── repeat-sender escalation ─────────────────────────────────────────────────

def test_third_flagged_message_from_same_sender_escalates(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    r1 = monitor(srv, a["k"], "a", sender="Dana")
    r2 = monitor(srv, a["k"], "b", sender="Dana (2 new messages)")     # same person, counter suffix
    r3 = monitor(srv, a["k"], "c", sender=" dana (3 messages)")
    assert [r1["repeated"], r2["repeated"], r3["repeated"]] == [False, False, True]
    assert r3["severity"] == 3 and r3["notified"] == "now"


def test_repeat_ignores_other_senders_old_alerts_and_borderline(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    monitor(srv, a["k"], "a", sender="Group: Dana")
    monitor(srv, a["k"], "b", sender="Group: Noa")            # same group, different person
    old = monitor(srv, a["k"], "c", sender="Group: Dana")["alert_id"]
    srv.set(Alert, old, timestamp=NOW() - timedelta(hours=25))
    assert monitor(srv, a["k"], "d", sender="Group: Dana")["repeated"] is False
    assert monitor(srv, a["k"], "e", sender=None)["repeated"] is False


def test_severity_caps_at_3(srv):
    a = family_with_child(srv)
    srv.classify_with(THREAT)
    for _ in range(4):
        out = monitor(srv, a["k"], "t", sender="X")
    assert out["repeated"] and out["severity"] == 3


# ── pushes ───────────────────────────────────────────────────────────────────

def test_push_cooldown_and_severity3_bypass(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    assert monitor(srv, a["k"], "1")["notified"] == "now"
    assert monitor(srv, a["k"], "2")["notified"] == "cooldown"
    assert monitor(srv, a["k"], "3", app="Instagram")["notified"] == "now"      # cooldown is per app
    srv.classify_with(THREAT)
    assert monitor(srv, a["k"], "4")["notified"] == "now"
    assert len(srv.pushes) == 3


def test_quiet_hours_and_urgent_only_defer_but_threat_pushes(srv):
    a = family_with_child(srv)
    n = NOW()
    _settings(srv, a["g"], quiet_hours={"enabled": True, "start": (n - timedelta(hours=1)).strftime("%H:%M"),
                                        "end": (n + timedelta(hours=1)).strftime("%H:%M")},
              timezone=None, utc_offset_minutes=0)
    srv.classify_with(INSULT)
    assert monitor(srv, a["k"], "1")["notified"] == "deferred"
    srv.classify_with(THREAT)
    assert monitor(srv, a["k"], "2")["notified"] == "now"
    _settings(srv, a["g"], quiet_hours={"enabled": False}, push_mode="urgent_only")
    srv.classify_with(INSULT)
    assert monitor(srv, a["k"], "3", app="Telegram")["notified"] == "deferred"


def test_push_text_never_contains_message(srv):
    a = family_with_child(srv)
    srv.classify_with(THREAT)
    monitor(srv, a["k"], "PUSH-SECRET i know where you live", sender="Stranger")
    (tok, title, body), = srv.pushes
    assert tok == "guardian-device" and "URGENT" in title
    assert "PUSH-SECRET" not in title + body and "Kid" in body


# ── workflow, filters ────────────────────────────────────────────────────────

def test_status_workflow_and_feedback_opt_in(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    aid = monitor(srv, a["k"], "FEEDBACK-SECRET")["alert_id"]
    out = srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="false_positive", note=" friends "))
    assert out == {"status": "false_positive", "feedback_recorded": True, "text_shared": False}
    fb = srv.rows(ModelFeedback)[0]
    assert fb.text is None and fb.verdict == "false_positive" and fb.categories == "insult"
    srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="resolved", share_text=True))
    assert srv.rows(ModelFeedback)[0].text == "FEEDBACK-SECRET" and srv.count(ModelFeedback) == 1
    got = srv.call(alerts.get_alerts, a["g"])[0]
    assert got.status == "resolved" and got.guardian_note == "friends" and got.is_read
    srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="seen"))
    assert srv.count(ModelFeedback) == 0                     # verdict withdrawn
    # audit log never carries the text
    assert not any("FEEDBACK-SECRET" in (r.detail or "") for r in srv.rows(AuditLog))


def test_delete_alert_deletes_shared_feedback_text(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    aid = monitor(srv, a["k"], "DELETE-ME")["alert_id"]
    srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="resolved", share_text=True))
    srv.call(alerts.delete_alert, a["g"], alert_id=aid)
    assert srv.count(Alert) == 0
    fb = srv.rows(ModelFeedback)[0]
    assert fb.text is None and fb.alert_id is None and fb.verdict == "confirmed"
    assert not any("DELETE-ME" in v for v in srv.all_stored_values())


def test_read_marks_seen(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    aid = monitor(srv, a["k"], "x")["alert_id"]
    srv.call(alerts.mark_read, a["g"], alert_id=aid)
    got = srv.call(alerts.get_alerts, a["g"])[0]
    assert got.is_read and got.status == "seen"


def test_get_alerts_filters_and_paging(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    ids = [monitor(srv, a["k"], f"m{i}", app=f"app{i}")["alert_id"] for i in range(5)]
    base = NOW() - timedelta(hours=1)
    for i, aid in enumerate(ids):
        srv.set(Alert, aid, timestamp=base + timedelta(minutes=i))
    srv.classify_with(THREAT)
    hi = monitor(srv, a["k"], "t")["alert_id"]
    page1 = srv.call(alerts.get_alerts, a["g"], limit=3)
    assert [x.id for x in page1] == [hi, ids[4], ids[3]]
    before = page1[-1].timestamp.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    page2 = srv.call(alerts.get_alerts, a["g"], limit=3, before=before)
    assert [x.id for x in page2] == [ids[2], ids[1], ids[0]]
    assert [x.id for x in srv.call(alerts.get_alerts, a["g"], min_severity=3)] == [hi]
    srv.call(alerts.set_status, a["g"], alert_id=ids[0], body=AlertStatusUpdate(status="resolved"))
    assert [x.id for x in srv.call(alerts.get_alerts, a["g"], status="resolved")] == [ids[0]]
    assert len(srv.call(alerts.get_alerts, a["g"], status="new,seen")) == 5
    assert srv.fail(alerts.get_alerts, a["g"], status="open")[0] == 422     # the Flutter app's word
    assert srv.fail(alerts.get_alerts, a["g"], since="yesterday")[0] == 422


def test_pre_v3_rows_get_status_from_is_read(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    aid = monitor(srv, a["k"], "x")["alert_id"]
    srv.set(Alert, aid, status=None, is_read=True, severity=None, categories=None, scores=None)
    got = srv.call(alerts.get_alerts, a["g"])[0]
    assert got.status == "seen" and got.severity == 2 and got.categories == ["bullying"] and got.scores == {}
    assert [x.id for x in srv.call(alerts.get_alerts, a["g"], status="seen")] == [aid]


# ── retention ────────────────────────────────────────────────────────────────

def test_retention_purge_on_get_alerts(srv):
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    old = monitor(srv, a["k"], "OLD-TEXT")["alert_id"]
    keep = monitor(srv, a["k"], "new", app="Other")["alert_id"]
    srv.set(Alert, old, timestamp=NOW() - timedelta(days=retention.RETENTION_DAYS, minutes=1))
    assert [x.id for x in srv.call(alerts.get_alerts, a["g"])] == [keep]
    assert not any("OLD-TEXT" in v for v in srv.all_stored_values())


def test_family_retention_shorter_and_other_tables(srv):
    a = family_with_child(srv)
    _settings(srv, a["g"], retention_days=7)
    srv.classify_with(INSULT)
    eight = monitor(srv, a["k"], "8d")["alert_id"]
    six = monitor(srv, a["k"], "6d", app="B")["alert_id"]
    srv.set(Alert, eight, timestamp=NOW() - timedelta(days=8))
    srv.set(Alert, six, timestamp=NOW() - timedelta(days=6))
    rt = srv.rows(RefreshToken)[0]
    srv.set(RefreshToken, rt.id, expires_at=NOW() - timedelta(days=8))
    with srv.session() as db:
        db.add(AuditLog(family_id=a["family_id"], action="old", created_at=NOW() - timedelta(days=181)))
        db.add(ModelFeedback(family_id=a["family_id"], verdict="confirmed", text="old shared",
                             created_at=NOW() - timedelta(days=181)))
        db.add(CheckIn(family_id=a["family_id"], child_id=a["k_id"], initiator="child", response="ok",
                       created_at=NOW() - timedelta(days=8)))
        db.commit()
    n = srv.run(retention.purge_expired)
    assert n["alerts"] == 1 and n["audit"] == 1 and n["feedback"] == 1 and n["checkins"] == 1
    assert n["refresh_tokens"] == 1
    assert [x.id for x in srv.rows(Alert)] == [six]


def test_retention_days_cannot_exceed_server_limit(srv):
    a = family_with_child(srv)
    with pytest.raises(Exception):
        _settings(srv, a["g"], retention_days=retention.RETENTION_DAYS + 1)


# ── digest job ───────────────────────────────────────────────────────────────

def test_daily_digest_sent_once_per_day_without_text(srv):
    a = family_with_child(srv)
    _settings(srv, a["g"], daily_digest=True, digest_hour=0, timezone=None, utc_offset_minutes=0)
    srv.classify_with(INSULT)
    monitor(srv, a["k"], "DIGEST-SECRET")
    srv.pushes.clear()
    assert srv.run(jobs.send_due_digests) == 1
    assert srv.run(jobs.send_due_digests) == 0
    (_, title, body), = srv.pushes
    assert "Daily summary" in title and "DIGEST-SECRET" not in title + body
    digest = srv.call(alerts.get_digest, a["g"])
    assert digest["total"] == 1 and "DIGEST-SECRET" not in json.dumps(digest)


def test_digest_skips_families_without_alerts(srv):
    a = family_with_child(srv)
    _settings(srv, a["g"], daily_digest=True, digest_hour=0, timezone=None, utc_offset_minutes=0)
    assert srv.run(jobs.send_due_digests) == 0 and srv.pushes == []
    assert srv.rows(Family)[0].last_digest_at is not None


# ── classify endpoint ────────────────────────────────────────────────────────

def test_classify_endpoint_shapes(srv):
    srv.classify_with(INSULT)
    r = srv.call(classify.classify_text, body=ClassifyRequest(text="dumb"))
    assert r.label == "BULLYING" and r.is_bullying and r.confidence == 0.95 and r.flagged == ["insult"]
    srv.classify_with(lambda t: SAFE)
    r = srv.call(classify.classify_text, body=ClassifyRequest(text="hi"))
    assert r.label == "SAFE" and not r.is_bullying and abs(r.confidence - 0.95) < 1e-9
    with pytest.raises(Exception):
        ClassifyRequest(text="z" * 2001)


def test_classify_errors(srv):
    def missing(t):
        raise api.classifier.ModelUnavailable("No model")

    def broken(t):
        raise RuntimeError("tensor shape")
    srv.classify_with(missing)
    assert srv.fail(classify.classify_text, body=ClassifyRequest(text="hi"))[0] == 503
    srv.classify_with(broken)
    assert srv.fail(classify.classify_text, body=ClassifyRequest(text="hi"))[0] == 500


def test_classify_stores_nothing(srv):
    srv.classify_with(THREAT)
    srv.call(classify.classify_text, body=ClassifyRequest(text="CLASSIFY-SECRET"))
    assert not any("CLASSIFY-SECRET" in v for v in srv.all_stored_values())


# ── privacy: logs ────────────────────────────────────────────────────────────

def test_message_text_never_in_logs(srv, caplog):
    caplog.set_level(logging.DEBUG)
    a = family_with_child(srv)
    _settings(srv, a["g"], daily_digest=True, digest_hour=0, timezone=None, utc_offset_minutes=0)
    secret = "LOG-SECRET-7f3a"
    monitor(srv, a["k"], f"safe {secret}")
    srv.classify_with(INSULT)
    aid = monitor(srv, a["k"], f"insult {secret}", sender=f"sender {secret}")["alert_id"]
    srv.classify_with(THREAT)
    monitor(srv, a["k"], f"threat {secret}", sender="X")
    srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="resolved", share_text=True))
    srv.call(alerts.explain, a["g"], alert_id=aid)
    srv.call(alerts.get_alerts, a["g"])
    srv.run(jobs.send_due_digests)
    srv.run(retention.purge_expired)
    srv.call(classify.classify_text, body=ClassifyRequest(text=f"classify {secret}"))
    assert caplog.records, "expected some log lines (alert stored ...)"
    assert secret not in caplog.text
    assert all(secret not in str(r.args) for r in caplog.records)


def test_summaries_and_explain_never_quote_text(srv):
    from api.routers import reports
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    aid = monitor(srv, a["k"], "QUOTE-SECRET", sender="Dana")["alert_id"]
    for out in (srv.call(alerts.explain, a["g"], alert_id=aid), srv.call(alerts.get_digest, a["g"]),
                srv.call(alerts.get_senders, a["g"]), srv.call(reports.wellbeing, a["g"])):
        assert "QUOTE-SECRET" not in json.dumps(out, default=str)
    assert "Dana" not in json.dumps(srv.call(reports.wellbeing, a["g"]), default=str)   # no sender names


@pytest.mark.xfail(strict=True, reason="BUG-POL-1: utc_offset_minutes is only a fallback when the IANA "
                   "zone fails, and timezone defaults to 'Asia/Jerusalem', so a family that sends only "
                   "utc_offset_minutes (what docs/API_CHANGES.md tells the app to send) gets quiet hours "
                   "and the digest in Israel time. Fix (api/policy.py normalize_settings): when "
                   "utc_offset_minutes is in the update and timezone is not, set timezone to None.")
def test_utc_offset_alone_drives_quiet_hours(srv):
    a = family_with_child(srv)
    off = -300                                   # New York winter
    local_now = NOW() + timedelta(minutes=off)
    _settings(srv, a["g"], utc_offset_minutes=off,
              quiet_hours={"enabled": True, "start": (local_now - timedelta(hours=1)).strftime("%H:%M"),
                           "end": (local_now + timedelta(hours=1)).strftime("%H:%M")})
    srv.classify_with(INSULT)
    assert monitor(srv, a["k"], "x")["notified"] == "deferred"


def test_in_app_digest_and_push_digest_disagree_on_false_positives(srv):
    """Documents BUG-DIG-1 (low): the daily push leaves out alerts marked false_positive, the
    in-app GET /alerts/digest card counts them."""
    a = family_with_child(srv)
    srv.classify_with(INSULT)
    aid = monitor(srv, a["k"], "x")["alert_id"]
    srv.call(alerts.set_status, a["g"], alert_id=aid, body=AlertStatusUpdate(status="false_positive"))
    assert srv.call(alerts.get_digest, a["g"])["total"] == 1          # push job would say 0
