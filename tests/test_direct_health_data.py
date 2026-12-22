"""Night round 5: the protection-health push tells the app which child it is about,
and a stopped message listener shows as "attention" (not "on")."""
from datetime import datetime, timedelta, timezone

from api import jobs
from api.devices import protection_state
from api.models import DeviceToken
from api.routers import devices, family
from directlib import family_with_child

NOW = lambda: datetime.now(timezone.utc)   # noqa: E731


def _pair(srv, a):
    return srv.call(devices.register_device, a["k"], body=devices.DeviceRegister(name="Pixel"))


def _hb(srv, tok, **kw):
    body = {"notification_access": True, "listener_connected": True,
            "battery_optimization_exempt": True, "queued": 0, **kw}
    return srv.call(devices.heartbeat, tok, body=devices.HeartbeatRequest(**body))


def test_health_push_carries_child_id(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    _hb(srv, d["device_token"], notification_access=False)
    assert srv.run(jobs.send_health_alerts) == 1
    assert srv.push_data[-1] == {"type": "protection", "child_id": a["k_id"], "state": "off"}


def test_silent_push_carries_child_id(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    _hb(srv, d["device_token"])
    srv.set(DeviceToken, d["device_id"], last_heartbeat_at=NOW() - timedelta(hours=27))
    assert srv.run(jobs.send_health_alerts) == 1
    assert srv.push_data[-1]["state"] == "silent"


def test_listener_stopped_is_attention():
    now = NOW()
    base = {"last_heartbeat_at": now, "notification_access": True, "battery_exempt": True, "queued": 0}
    assert protection_state({**base, "listener_connected": True}, now)["state"] == "on"
    assert protection_state({**base, "listener_connected": None}, now)["state"] == "on"  # older app
    p = protection_state({**base, "listener_connected": False}, now)
    assert p["state"] == "attention" and p["protection_on"] is True
    assert "listener" in p["reasons"][0]
    # access off still wins
    assert protection_state({**base, "notification_access": False, "listener_connected": False},
                            now)["state"] == "off"


def test_listener_stopped_shows_in_members(srv):
    a = family_with_child(srv)
    d = _pair(srv, a)
    _hb(srv, d["device_token"], listener_connected=False)
    ch = srv.call(family.list_members, a["g"])["children"][0]
    assert ch["protection"] == "attention" and ch["protection_on"] is True
    assert srv.run(jobs.send_health_alerts) == 0     # attention never pushes
