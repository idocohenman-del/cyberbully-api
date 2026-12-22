"""Child device tokens and protection health (Round 3). Pure Python, unit-tested.

Why: the child's access token lives 24 h. The native sender on the child's phone used
it, so protection paused every day until the child opened the app. A device token is
a long random secret, bound to one child, one family and one phone:

  * only its SHA-256 is stored (a database leak does not leak tokens);
  * it is scoped: it can send messages to classify, report health, press "I need help"
    and read the phone's config. It cannot read alerts or anything else;
  * it does not expire on a timer, but the guardian (or the child signing out, or
    "sign out everywhere") revokes it, and it stops working if the child leaves the family.
"""
from datetime import timedelta

from .crypto_util import new_token
from .i18n import t
from .timeutil import as_utc

DEVICE_PREFIX = "cbgd_"
SCOPES = ("monitor", "heartbeat", "help", "config")
MAX_DEVICES_PER_CHILD = 3
LAST_USED_EVERY = timedelta(minutes=10)     # write last_used_at at most this often (no write per message)

# Heartbeat every 6 h (+1 h flex); Doze can delay jobs further, so "silent" starts at 14 h
# and a guardian is only pushed after a full day of silence.
STALE_AFTER = timedelta(hours=14)
PUSH_SILENT_AFTER = timedelta(hours=26)
QUEUE_WARN = 20


def new_device_token() -> str:
    return DEVICE_PREFIX + new_token(32)


def is_device_token(raw) -> bool:
    return isinstance(raw, str) and raw.startswith(DEVICE_PREFIX) and len(raw) > len(DEVICE_PREFIX) + 20


def parse_scopes(value) -> set:
    return {s for s in (value or "").split(",") if s in SCOPES}


def has_scope(value, scope: str) -> bool:
    return scope in parse_scopes(value)


def protection_state(hb: dict, now, lang: str = "en") -> dict:
    """hb: last_heartbeat_at (aware UTC or None), notification_access, listener_connected,
    battery_exempt, queued. Returns {state, protection_on, reasons[], reason_codes[]}.

    state: on | attention (works, but something could be better) | silent (no report for a
    while: phone off, app removed, no internet) | off (notification access turned off) |
    unknown (never reported: old app or not set up yet).
    reasons = plain-language lines in `lang`; reason_codes = the same, as stable keys
    (not_reported, access_off, stale, listener_paused, battery_optimized, queue_backlog)
    for the app to match on in any language."""
    if not hb or hb.get("last_heartbeat_at") is None:
        return {"state": "unknown", "protection_on": None,
                "reasons": [t(lang, "The phone has not reported yet.")], "reason_codes": ["not_reported"]}
    last = as_utc(hb["last_heartbeat_at"])
    now = as_utc(now)
    age = now - last
    reasons, codes, state = [], [], "on"
    if hb.get("notification_access") is False:
        state = "off"
        reasons.append(t(lang, "Notification access is turned off on the phone, so messages cannot be checked."))
        codes.append("access_off")
    if age > STALE_AFTER:
        hours = int(age.total_seconds() // 3600)
        if state != "off":
            state = "silent"
        reasons.append(t(lang, "The phone has not checked in for {hours} hours (switched off, no internet, "
                               "or the app was removed).", hours=hours))
        codes.append("stale")
    if state == "on":
        if hb.get("notification_access") is True and hb.get("listener_connected") is False:
            # Night round 5: access is on, but Android stopped the app's message listener.
            state = "attention"
            reasons.append(t(lang, "Android paused the message listener on the phone. Opening the app "
                                   "on the phone usually restarts it."))
            codes.append("listener_paused")
        if hb.get("battery_exempt") is False:
            state = "attention"
            reasons.append(t(lang, "Battery optimisation is on: protection may be delayed when the phone rests."))
            codes.append("battery_optimized")
        if int(hb.get("queued") or 0) >= QUEUE_WARN:
            state = "attention"
            reasons.append(t(lang, "{n} messages are waiting for internet on the phone.", n=int(hb["queued"])))
            codes.append("queue_backlog")
    return {"state": state, "protection_on": state in ("on", "attention"), "reasons": reasons,
            "reason_codes": codes}


def health_push(state: str, notified_state, last_heartbeat_at, now):
    """Which guardian push (if any) a state change deserves. Returns 'off' / 'silent' / None.
    One push per problem: nothing again until the state changes."""
    if state not in ("off", "silent") or notified_state == state:
        return None
    if state == "silent" and (last_heartbeat_at is None
                              or as_utc(now) - as_utc(last_heartbeat_at) < PUSH_SILENT_AFTER):
        return None
    return state


def clamp_posted_at(posted_at, now, max_age=timedelta(hours=24)):
    """When the phone saw the message (queued sends can be hours late). Future or very old
    values (wrong phone clock) fall back to the receive time."""
    if posted_at is None:
        return as_utc(now)
    p, n = as_utc(posted_at), as_utc(now)
    if p > n + timedelta(minutes=5) or p < n - max_age:
        return n
    return min(p, n)
