"""Night round: POST /alerts/test, the child's "Test protection" button. Direct calls
(tests/directlib.py), so it runs with the real or the fake stack."""
from api.models import Alert, ModelFeedback
from api.routers import alerts, devices, family, reports
from api.schemas import AlertStatusUpdate, FamilyJoinRequest
from directlib import family_with_child, monitor, register, verdict


def _pair(srv, a):
    return srv.call(devices.register_device, a["k"], body=devices.DeviceRegister(name="Pixel"))


def test_test_alert_with_device_token_pushes_and_is_marked(srv):
    a = family_with_child(srv)
    tok = _pair(srv, a)["device_token"]
    srv.classify_with(lambda t: verdict("insult"))
    out = srv.call(alerts.test_alert, tok)
    assert out["status"] == "sent" and out["notified_guardians"] == 1
    assert out["model_ok"] is True and out["model_flagged"] is True
    assert srv.pushes and srv.pushes[-1][1] == "Test alert"
    listed = srv.call(alerts.get_alerts, a["g"])
    assert len(listed) == 1 and listed[0].is_test is True and listed[0].categories == ["test"]
    assert "TEST" in listed[0].message_text


def test_test_alert_with_access_token_and_model_failure(srv):
    a = family_with_child(srv)

    def boom(t):
        raise FileNotFoundError("no model")
    srv.classify_with(boom)
    out = srv.call(alerts.test_alert, a["k"])
    assert out["model_ok"] is False and out["status"] == "sent"


def test_only_newest_test_alert_is_kept(srv):
    a = family_with_child(srv)
    srv.call(alerts.test_alert, a["k"])
    srv.call(alerts.test_alert, a["k"])
    assert srv.count(Alert) == 1


def test_test_alert_needs_linked_child(srv):
    g = register(srv, "g@example.com", "guardian", "111111111")
    assert srv.fail(alerts.test_alert, g.access_token)[0] == 403
    k = register(srv, "k@example.com", "child", "123456789")
    assert srv.fail(alerts.test_alert, k.access_token)[0] == 400


def test_test_alerts_left_out_of_summaries_and_feedback(srv):
    a = family_with_child(srv)
    srv.call(alerts.test_alert, a["k"])
    assert srv.call(alerts.get_digest, a["g"])["total"] == 0
    w = srv.call(reports.wellbeing, a["g"])
    assert all(c["alerts_total"] == 0 for c in w["children"])
    tid = srv.call(alerts.get_alerts, a["g"])[0].id
    r = srv.call(alerts.set_status, a["g"], alert_id=tid, body=AlertStatusUpdate(status="resolved", share_text=True))
    assert r["feedback_recorded"] is False and srv.count(ModelFeedback) == 0
    # a real alert still works and still gets its own push right after a test push
    srv.classify_with(lambda t: verdict("insult"))
    before = len(srv.pushes)
    v = monitor(srv, a["k"], "x", app="WhatsApp")
    assert v["flagged"] and v["notified"] == "now" and len(srv.pushes) == before + 1
    assert srv.call(alerts.get_digest, a["g"])["total"] == 1


def test_test_alert_does_not_count_as_repeat(srv):
    a = family_with_child(srv)
    srv.classify_with(lambda t: verdict("insult"))
    for _ in range(3):
        srv.call(alerts.test_alert, a["k"])
    assert monitor(srv, a["k"], "x", sender="Bob")["repeated"] is False
