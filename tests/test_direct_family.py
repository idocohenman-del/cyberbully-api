"""Family, invite and co-guardian flows, and cross-family isolation: a guardian must never
see or touch another family's children, alerts, check-ins, reports or audit log."""
from datetime import datetime, timedelta, timezone

import pytest

from api.models import Alert, AuditLog, Family, FamilyGuardian, FamilyMember, RegisteredChild
from api.routers import alerts, auth, checkins, family, family_admin, reports
from api.schemas import (AlertStatusUpdate, CheckInCreate, CheckInReply, FamilyJoinRequest,
                         FCMTokenUpdate, GuardianJoinRequest, RegisteredChildRequest)
from directlib import family_with_child, monitor, register, verdict


def _join(srv, tok, code):
    return srv.call(family.join_family, tok, body=FamilyJoinRequest(invite_code=code))


def _add_rc(srv, tok, idn, first="Kid"):
    return srv.call(family.add_registered_child, tok,
                    body=RegisteredChildRequest(first_name=first, last_name="User", id_number=idn))


# ── family + child invite ────────────────────────────────────────────────────

def test_create_family_is_idempotent_and_guardian_only(srv):
    g = register(srv, "g@example.com", "guardian").access_token
    a = srv.call(family.create_family, g)
    assert srv.call(family.create_family, g).family_id == a.family_id
    k = register(srv, "k@example.com", "child").access_token
    assert srv.fail(family.create_family, k)[0] == 403


def test_join_requires_matching_unlinked_registration(srv):
    g = register(srv, "g@example.com", "guardian").access_token
    code = srv.call(family.create_family, g).invite_code
    k = register(srv, "k@example.com", "child", id_number="123456789").access_token
    assert srv.fail(family.join_family, k, body=FamilyJoinRequest(invite_code=code))[0] == 403   # none registered
    _add_rc(srv, g, "999999999")
    assert srv.fail(family.join_family, k, body=FamilyJoinRequest(invite_code=code))[0] == 403   # wrong ID
    _add_rc(srv, g, "123-456-789")               # dashes ignored when hashing
    assert _join(srv, k, f"  {code.lower()} ")["status"] == "joined"
    assert _join(srv, k, code)["status"] == "already_joined"
    # a second child account with the same ID cannot take over the linked registration
    k2 = register(srv, "k2@example.com", "child", id_number="123456789").access_token
    assert srv.fail(family.join_family, k2, body=FamilyJoinRequest(invite_code=code))[0] == 403


def test_join_bad_code_404_and_guardian_cannot_join_as_child(srv):
    g = register(srv, "g@example.com", "guardian").access_token
    code = srv.call(family.create_family, g).invite_code
    k = register(srv, "k@example.com", "child").access_token
    assert srv.fail(family.join_family, k, body=FamilyJoinRequest(invite_code="NOPE1234"))[0] == 404
    assert srv.fail(family.join_family, g, body=FamilyJoinRequest(invite_code=code))[0] == 403


def test_unverified_join_only_by_server_env(srv, monkeypatch):
    g = register(srv, "g@example.com", "guardian").access_token
    code = srv.call(family.create_family, g).invite_code
    k = register(srv, "k@example.com", "child").access_token
    assert srv.fail(family.join_family, k, body=FamilyJoinRequest(invite_code=code))[0] == 403
    monkeypatch.setenv("ALLOW_UNVERIFIED_JOIN", "1")
    assert _join(srv, k, code)["status"] == "joined"


def test_child_cannot_be_in_two_families(srv):
    a = family_with_child(srv, "a", child_id="123456789")
    gb = register(srv, "b-g@example.com", "guardian").access_token
    code_b = srv.call(family.create_family, gb).invite_code
    _add_rc(srv, gb, "123456789")
    code, _ = srv.fail(family.join_family, a["k"], body=FamilyJoinRequest(invite_code=code_b))
    assert code == 409
    assert srv.count(FamilyMember) == 1


def test_registered_children_never_return_raw_id(srv):
    g = register(srv, "g@example.com", "guardian").access_token
    srv.call(family.create_family, g)
    out = _add_rc(srv, g, "123456789")
    assert out.id_number == "******789"
    listed = srv.call(family.list_registered_children, g)
    assert listed[0]["id_number"] == "******789" and "123456789" not in str(listed)
    assert "123456789" not in srv.all_stored_values()


def test_remove_child_unlinks_registration_so_child_can_rejoin(srv):
    a = family_with_child(srv, "a")
    srv.call(family.remove_child, a["g"], child_id=a["k_id"])
    assert srv.count(FamilyMember) == 0
    assert srv.rows(RegisteredChild)[0].linked_child_id is None
    assert _join(srv, a["k"], a["invite"])["status"] == "joined"


def test_invite_rotation_kills_old_code_keeps_children(srv):
    a = family_with_child(srv, "a")
    new = srv.call(family_admin.rotate_invite, a["g"])["invite_code"]
    assert new != a["invite"]
    k2 = register(srv, "k2@example.com", "child", id_number="222222222").access_token
    _add_rc(srv, a["g"], "222222222")
    assert srv.fail(family.join_family, k2, body=FamilyJoinRequest(invite_code=a["invite"]))[0] == 404
    assert _join(srv, k2, new)["status"] == "joined"
    assert srv.count(FamilyMember) == 2
    assert [r.action for r in srv.rows(AuditLog) if r.action == "invite.rotate"]


# ── co-guardians ─────────────────────────────────────────────────────────────

def _co_guardian(srv, a, email="co@example.com"):
    code = srv.call(family_admin.invite_guardian, a["g"])["code"]
    co = register(srv, email, "guardian", first="Co").access_token
    srv.call(family.create_family, co)          # the app creates an (empty) family on first open
    out = srv.call(family_admin.join_as_guardian, co, body=GuardianJoinRequest(code=code.lower()))
    assert out["status"] == "joined" and out["family_id"] == a["family_id"]
    return co, code


def test_co_guardian_join_is_single_use_and_replaces_empty_family(srv):
    a = family_with_child(srv, "a")
    co, code = _co_guardian(srv, a)
    assert srv.count(Family) == 1                       # the empty family was removed
    third = register(srv, "third@example.com", "guardian").access_token
    assert srv.fail(family_admin.join_as_guardian, third, body=GuardianJoinRequest(code=code))[0] == 404
    gl = srv.call(family_admin.list_guardians, co)
    assert [g["is_owner"] for g in gl["guardians"]] == [True, False]
    assert gl["invite_pending"] is False


def test_co_guardian_invite_expires_and_owner_only(srv):
    a = family_with_child(srv, "a")
    code = srv.call(family_admin.invite_guardian, a["g"])["code"]
    srv.set(Family, a["family_id"], guardian_invite_expires=datetime.now(timezone.utc) - timedelta(minutes=1))
    co = register(srv, "co@example.com", "guardian").access_token
    assert srv.fail(family_admin.join_as_guardian, co, body=GuardianJoinRequest(code=code))[0] == 404
    co2, _ = _co_guardian(srv, a, "co2@example.com")
    assert srv.fail(family_admin.invite_guardian, co2)[0] == 403          # co-guardian cannot invite
    assert srv.fail(family_admin.join_as_guardian, a["k"], body=GuardianJoinRequest(code="ABCDEFGH"))[0] == 403


def test_guardian_with_children_cannot_join_another_family(srv):
    a = family_with_child(srv, "a")
    b = family_with_child(srv, "b", child_id="987654321")
    code = srv.call(family_admin.invite_guardian, a["g"])["code"]
    assert srv.fail(family_admin.join_as_guardian, b["g"], body=GuardianJoinRequest(code=code))[0] == 409
    assert srv.fail(family_admin.join_as_guardian, a["g"], body=GuardianJoinRequest(code=code))[0] == 400


def test_co_guardian_sees_alerts_and_both_get_pushes(srv):
    a = family_with_child(srv, "a")
    co, _ = _co_guardian(srv, a)
    srv.call(auth.update_fcm_token, co, body=FCMTokenUpdate(fcm_token="co-device"))
    srv.classify_with(lambda t: verdict("threat", severity=3))
    monitor(srv, a["k"], "i will find you")
    assert {p[0] for p in srv.pushes} == {"guardian-device", "co-device"}
    assert len(srv.call(alerts.get_alerts, co)) == 1


def test_same_fcm_token_on_two_guardians_pushes_once(srv):
    a = family_with_child(srv, "a")
    co, _ = _co_guardian(srv, a)
    srv.call(auth.update_fcm_token, co, body=FCMTokenUpdate(fcm_token="guardian-device"))
    srv.classify_with(lambda t: verdict("threat", severity=3))
    monitor(srv, a["k"], "x")
    assert len(srv.pushes) == 1


def test_remove_and_leave_co_guardian(srv):
    a = family_with_child(srv, "a")
    co, _ = _co_guardian(srv, a)
    co_id = srv.rows(FamilyGuardian)[0].guardian_id
    assert srv.fail(family_admin.remove_guardian, co, guardian_id=a["g_id"])[0] == 400     # owner stays
    assert srv.call(family_admin.remove_guardian, co, guardian_id=co_id)["status"] == "removed"
    assert srv.call(alerts.get_alerts, co) == []          # no longer in the family
    co2, _ = _co_guardian(srv, a, "co2@example.com")
    co2_id = [g.guardian_id for g in srv.rows(FamilyGuardian)][0]
    assert srv.call(family_admin.remove_guardian, a["g"], guardian_id=co2_id)["status"] == "removed"


# ── cross-family isolation ───────────────────────────────────────────────────

@pytest.fixture
def two_families(srv):
    a = family_with_child(srv, "a", child_id="123456789", fcm="a-device")
    b = family_with_child(srv, "b", child_id="987654321", fcm="b-device")
    srv.classify_with(lambda t: verdict("insult", severity=2))
    a["alert"] = monitor(srv, a["k"], "family A secret text", sender="Bully")["alert_id"]
    b["alert"] = monitor(srv, b["k"], "family B secret text", sender="Other")["alert_id"]
    a["checkin"] = srv.call(checkins.send_checkin, a["g"],
                            body=CheckInCreate(child_id=a["k_id"], template_id="proud"))["id"]
    return a, b


def test_guardian_lists_only_own_family(srv, two_families):
    a, b = two_families
    got = srv.call(alerts.get_alerts, b["g"])
    assert [x.id for x in got] == [b["alert"]]
    assert srv.call(alerts.get_alerts, b["g"], child_id=a["k_id"]) == []
    assert "family A" not in str(srv.call(alerts.get_digest, b["g"]))
    assert srv.call(alerts.get_senders, b["g"], child_id=a["k_id"]) == []
    assert [c["id"] for c in srv.call(family.list_members, b["g"])["children"]] == [b["k_id"]]
    assert srv.call(checkins.list_checkins, b["g"], child_id=a["k_id"]) == []
    assert all(r["actor_id"] != a["g_id"] for r in srv.call(family_admin.get_audit, b["g"]))


def test_guardian_cannot_touch_other_familys_alert(srv, two_families):
    a, b = two_families
    for fn, kw in [(alerts.mark_read, {}), (alerts.delete_alert, {}), (alerts.explain, {}),
                   (alerts.set_status, {"body": AlertStatusUpdate(status="false_positive", share_text=True)})]:
        assert srv.fail(fn, b["g"], alert_id=a["alert"], **kw)[0] == 404, fn.__name__
    row = srv.rows(Alert, Alert.id == a["alert"])[0]
    assert row.is_read is False and (row.status or "new") == "new"


def test_guardian_cannot_reach_other_familys_child(srv, two_families):
    a, b = two_families
    assert srv.fail(checkins.send_checkin, b["g"], body=CheckInCreate(child_id=a["k_id"], template_id="proud"))[0] == 404
    assert srv.fail(reports.wellbeing, b["g"], child_id=a["k_id"])[0] == 404
    assert srv.fail(family.remove_child, b["g"], child_id=a["k_id"])[0] == 404
    assert srv.fail(checkins.acknowledge, b["g"], checkin_id=a["checkin"])[0] == 404
    rc_a = srv.rows(RegisteredChild, RegisteredChild.family_id == a["family_id"])[0].id
    assert srv.fail(family.remove_registered_child, b["g"], rc_id=rc_a)[0] == 404
    assert srv.count(FamilyMember) == 2


def test_child_cannot_answer_other_childs_checkin(srv, two_families):
    a, b = two_families
    assert srv.fail(checkins.reply, b["k"], checkin_id=a["checkin"], body=CheckInReply(response="ok"))[0] == 404


def test_child_cannot_use_guardian_routes(srv, two_families):
    a, _ = two_families
    for fn in (alerts.get_alerts, alerts.get_digest, alerts.get_senders, family.list_members, family_admin.get_settings, family_admin.get_audit, reports.wellbeing,
               checkins.templates):
        assert srv.fail(fn, a["k"])[0] == 403, fn.__name__
