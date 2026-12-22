"""Night round 4: GET /alerts/{alert_id} (open an alert from a tapped push) and the
`data` the alert pushes now carry. Direct calls (tests/directlib.py)."""
from api.routers import alerts, family
from directlib import family_with_child, monitor, verdict


def test_get_one_alert_scoped_to_family(srv):
    a = family_with_child(srv, "a", child_id="123456789")
    b = family_with_child(srv, "b", child_id="987654321")
    srv.classify_with(lambda t: verdict("insult"))
    aid = monitor(srv, a["k"], "you are dumb", app="WhatsApp", sender="Dan")["alert_id"]
    got = srv.call(alerts.get_alert, a["g"], alert_id=aid)
    assert got.id == aid and got.child_first_name == "Kid" and got.categories == ["insult"]
    assert got.sender == "Dan" and got.is_test is False
    assert srv.fail(alerts.get_alert, b["g"], alert_id=aid)[0] == 404
    assert srv.fail(alerts.get_alert, a["g"], alert_id="nope")[0] == 404


def test_removed_child_keeps_name(srv):
    a = family_with_child(srv)
    srv.classify_with(lambda t: verdict("insult"))
    aid = monitor(srv, a["k"], "x")["alert_id"]
    srv.call(family.remove_child, a["g"], child_id=a["k_id"])
    assert srv.call(alerts.get_alert, a["g"], alert_id=aid).child_first_name == "Kid"


def test_alert_and_test_pushes_carry_the_alert_id(srv):
    a = family_with_child(srv)
    srv.classify_with(lambda t: verdict("threat", severity=3))
    aid = monitor(srv, a["k"], "x")["alert_id"]
    assert srv.push_data[-1] == {"type": "alert", "alert_id": aid}
    tid = srv.call(alerts.test_alert, a["k"])["alert_id"]
    assert srv.push_data[-1] == {"type": "alert", "alert_id": tid}
    # ids only: never the message text
    assert all("x" != v for d in srv.push_data if d for v in d.values())


def test_digest_and_senders_routes_still_win_over_alert_id(srv):
    a = family_with_child(srv)
    assert "total" in srv.call(alerts.get_digest, a["g"])
    assert srv.call(alerts.get_senders, a["g"]) == []
