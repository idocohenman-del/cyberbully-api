"""Route table vs docs/API_CHANGES.md and vs what the Flutter app (branch frontend-power) calls.

The app's calls are listed here by hand from lib/services/api_service.dart,
lib/services/server_features.dart and android/.../Pipeline.kt (2026-12-21). A call the
server does not serve is an xfail with the reason, so the list doubles as a to-do."""
import pytest

from api.main import app


def _routes():
    out = set()
    for r in app.routes:
        for m in getattr(r, "methods", None) or ():
            if m != "HEAD":
                out.add(f"{m} {r.path}")
    return out


ROUTES = _routes()

DOCUMENTED_V3 = [
    "POST /auth/refresh", "POST /auth/logout", "POST /auth/logout-all", "PUT /auth/password",
    "GET /auth/sessions", "DELETE /auth/sessions/{session_id}", "POST /auth/delete-account",
    "GET /auth/export", "PUT /alerts/{alert_id}/status", "GET /alerts/{alert_id}/explain",
    "GET /alerts/digest", "GET /alerts/senders", "GET /family/settings", "PUT /family/settings",
    "GET /family/child-config", "POST /family/invite/rotate", "GET /family/guardians",
    "POST /family/guardians/invite", "POST /family/guardians/join", "DELETE /family/guardians/{guardian_id}",
    "GET /family/audit", "GET /checkins/templates", "POST /checkins", "GET /checkins",
    "PUT /checkins/{checkin_id}/ack", "GET /checkins/pending", "POST /checkins/{checkin_id}/reply",
    "POST /checkins/help", "GET /checkins/mine", "GET /reports/wellbeing",
]

V2_KEPT = [
    "POST /auth/register", "POST /auth/login", "PUT /auth/fcm-token", "POST /classify",
    "POST /family/create", "POST /family/join", "GET /family/members", "DELETE /family/members/{child_id}",
    "GET /family/child-status", "POST /family/registered-children", "GET /family/registered-children",
    "DELETE /family/registered-children/{rc_id}", "POST /alerts/monitor", "POST /alerts", "GET /alerts",
    "PUT /alerts/{alert_id}/read", "DELETE /alerts/{alert_id}", "GET /health",
]


@pytest.mark.parametrize("route", DOCUMENTED_V3 + V2_KEPT)
def test_route_exists(route):
    assert route in ROUTES


APP_CALLS_OK = [
    "POST /auth/register", "POST /auth/login", "PUT /auth/fcm-token", "GET /alerts",
    "PUT /alerts/{alert_id}/read", "DELETE /alerts/{alert_id}", "PUT /alerts/{alert_id}/status",
    "POST /family/create", "GET /family/members", "POST /family/join", "DELETE /family/members/{child_id}",
    "GET /family/registered-children", "POST /family/registered-children",
    "DELETE /family/registered-children/{rc_id}", "GET /family/child-status", "POST /alerts/monitor",
    "POST /auth/refresh",
    # app working tree (uncommitted) on 2026-12-21, served by Round 3:
    "POST /alerts/monitor/batch", "POST /devices/heartbeat", "POST /alerts/help", "POST /devices/register",
    "DELETE /devices/me", "GET /family/devices", "DELETE /family/devices/{device_id}",
    "GET /alerts/{alert_id}/coach", "GET /reports/insights", "GET /alerts/{alert_id}/explain",
    "GET /alerts/digest", "GET /checkins", "GET /checkins/pending", "GET /checkins/templates",
    "GET /family/child-config", "GET /family/guardians", "GET /family/settings", "PUT /family/settings",
    "GET /reports/wellbeing", "POST /auth/delete-account", "POST /auth/logout", "POST /auth/logout-all",
    "POST /checkins", "POST /checkins/{checkin_id}/reply", "POST /checkins/help",
    "POST /family/guardians/invite", "POST /family/guardians/join", "POST /family/invite/rotate",
    "DELETE /family/guardians/{guardian_id}", "PUT /checkins/{checkin_id}/ack",
    # night round (app branch night-feat): the child's "Test protection" button
    "POST /alerts/test",
    # night round 4: open an alert from a tapped push
    "GET /alerts/{alert_id}",
]


@pytest.mark.parametrize("route", APP_CALLS_OK)
def test_app_call_is_served(route):
    assert route in ROUTES


@pytest.mark.parametrize("route,why", [
    ("POST /alerts/help", "app calls POST /alerts/help {note}; server has POST /checkins/help {kind, note}"),
    ("POST /alerts/monitor/batch", "Pipeline.kt batch endpoint not built (app falls back to /alerts/monitor on 404)"),
    ("POST /devices/heartbeat", "Pipeline.kt heartbeat endpoint not built (app hides it)"),
])
def test_app_call_missing_on_server(route, why):
    if route not in ROUTES:
        pytest.xfail(why)


def test_app_status_words_match_server():
    """lib/models/alert.dart AlertStatus.wire: open / resolved / false_positive.
    Round 3 accepts 'open' (stored as 'seen'); GET /alerts?status= still only knows the four
    server words (see test_direct_alerts::test_get_alerts_filters_and_paging)."""
    from api.schemas import AlertStatusUpdate
    for word in ("open", "resolved", "false_positive"):
        AlertStatusUpdate(status=word)


def test_alert_by_id_route_is_registered_after_digest_and_senders():
    """FastAPI matches in order: GET /alerts/{alert_id} must not swallow /digest or /senders."""
    paths = [r.path for r in app.routes if "GET" in (getattr(r, "methods", None) or ())]
    assert "/alerts/{alert_id}" in paths
    assert paths.index("/alerts/digest") < paths.index("/alerts/{alert_id}")
    assert paths.index("/alerts/senders") < paths.index("/alerts/{alert_id}")
