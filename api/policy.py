"""Per-family settings and the rules that turn a model verdict into an alert and a push.

Pure Python (no FastAPI, no database) so it is unit-tested on its own in
tests/test_policy.py. The routes store the settings as JSON in families.settings.

Safety rules that no setting can switch off:
  * severity 3 (threat, sexual, self-harm, or a sender who keeps going) always pushes
    straight away, even in quiet hours or "urgent only" mode;
  * threat and self_harm can be made less sensitive but not turned off;
  * a child's "I need help" always pushes (see routers/checkins.py).
"""
import os
import re
from datetime import datetime, time, timedelta

from .predictor import BASE_SEVERITY, CATEGORIES
from .timeutil import local_time

SENSITIVITY_LEVELS = ("off", "low", "normal", "high")
PUSH_MODES = ("instant", "urgent_only")
NEVER_OFF = ("threat", "self_harm")
KNOWN_CATEGORIES = tuple(CATEGORIES) + ("bullying",)   # "bullying" = the old binary model

# "low": a category only counts when the model is this sure.
LOW_SENSITIVITY_MIN = float(os.getenv("LOW_SENSITIVITY_MIN", "0.85"))
# "high": also keep borderline messages at or above this score. They are stored as
# severity 1 and only show up in the app and the daily summary; they never push.
HIGH_SENSITIVITY_MIN = float(os.getenv("HIGH_SENSITIVITY_MIN", "0.40"))

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def default_settings(server_retention_days: int = 30) -> dict:
    return {
        "sensitivity":    {c: "normal" for c in KNOWN_CATEGORIES},
        "push_mode":      "instant",
        "quiet_hours":    {"enabled": False, "start": "22:00", "end": "07:00"},
        "daily_digest":   False,
        "digest_hour":    19,
        "timezone":       "Asia/Jerusalem",
        "utc_offset_minutes": 120,
        "monitored_apps": [],            # empty = every supported app
        "retention_days": server_retention_days,
        "checkins_enabled": True,
        # Round 3: school hours. 0 = Monday ... 6 = Sunday (Python weekday). Default Sun-Thu.
        # hold_pushes: non-urgent pushes wait until school ends (one catch-up push then).
        "school_hours":   {"enabled": False, "days": [0, 1, 2, 3, 6], "start": "08:00", "end": "14:00",
                           "hold_pushes": False},
        # Round 3: when quiet/school hours end, send ONE catch-up push for what was held.
        "catchup_push":   True,
        # Round 3: tell guardians when a child's phone stops protecting (access off / silent).
        "health_alerts":  True,
        # Night server5: one push a week ("This week: N alerts (M high risk)") on weekly_day
        # (0 = Monday ... 6 = Sunday) at digest_hour local time. Opt-in.
        "weekly_summary": False,
        "weekly_day":     6,
    }


class SettingsError(ValueError):
    pass


def normalize_settings(raw, server_retention_days: int = 30, base: dict = None) -> dict:
    """Merge `raw` (a partial update, or what is stored) over `base` / the defaults and
    validate it. Unknown keys are dropped. Raises SettingsError with a readable message."""
    out = default_settings(server_retention_days)
    if base:
        out.update({k: v for k, v in base.items() if k in out})
        out["sensitivity"] = {**default_settings()["sensitivity"],
                              **{c: lv for c, lv in (base.get("sensitivity") or {}).items()
                                 if c in KNOWN_CATEGORIES and lv in SENSITIVITY_LEVELS}}
        out["quiet_hours"] = {**default_settings()["quiet_hours"], **(base.get("quiet_hours") or {})}
        out["school_hours"] = _clean_school_hours({**default_settings()["school_hours"],
                                                   **(base.get("school_hours") or {})}, strict=False)
    raw = raw or {}
    if not isinstance(raw, dict):
        raise SettingsError("settings must be a JSON object")

    if "sensitivity" in raw:
        sens = raw["sensitivity"]
        if not isinstance(sens, dict):
            raise SettingsError("sensitivity must be an object {category: level}")
        for cat, level in sens.items():
            if cat not in KNOWN_CATEGORIES:
                raise SettingsError(f"unknown category '{cat}'")
            if level not in SENSITIVITY_LEVELS:
                raise SettingsError(f"sensitivity must be one of {', '.join(SENSITIVITY_LEVELS)}")
            if cat in NEVER_OFF and level == "off":
                raise SettingsError(f"'{cat}' cannot be turned off; use 'low' instead")
            out["sensitivity"][cat] = level

    if "push_mode" in raw:
        if raw["push_mode"] not in PUSH_MODES:
            raise SettingsError(f"push_mode must be one of {', '.join(PUSH_MODES)}")
        out["push_mode"] = raw["push_mode"]

    if "quiet_hours" in raw:
        qh = raw["quiet_hours"]
        if not isinstance(qh, dict):
            raise SettingsError("quiet_hours must be an object")
        merged = {**out["quiet_hours"], **qh}
        for k in ("start", "end"):
            if not isinstance(merged.get(k), str) or not _HHMM.match(merged[k]):
                raise SettingsError(f"quiet_hours.{k} must be HH:MM (24h)")
        out["quiet_hours"] = {"enabled": bool(merged.get("enabled")),
                              "start": merged["start"], "end": merged["end"]}

    if "daily_digest" in raw:
        out["daily_digest"] = bool(raw["daily_digest"])

    if "digest_hour" in raw:
        h = raw["digest_hour"]
        if not isinstance(h, int) or isinstance(h, bool) or not 0 <= h <= 23:
            raise SettingsError("digest_hour must be a whole number 0-23")
        out["digest_hour"] = h

    if "timezone" in raw:
        tz = raw["timezone"]
        if tz is not None and (not isinstance(tz, str) or len(tz) > 64):
            raise SettingsError("timezone must be an IANA name like 'Asia/Jerusalem'")
        out["timezone"] = tz

    if "utc_offset_minutes" in raw:
        m = raw["utc_offset_minutes"]
        if not isinstance(m, int) or isinstance(m, bool) or not -720 <= m <= 840:
            raise SettingsError("utc_offset_minutes must be between -720 and 840")
        out["utc_offset_minutes"] = m
        if "timezone" not in raw:
            # BUG-POL-1: an explicit offset with no timezone means "use this offset", not the
            # Asia/Jerusalem default (which would win over the offset).
            out["timezone"] = None

    if "monitored_apps" in raw:
        apps = raw["monitored_apps"]
        if not isinstance(apps, list) or len(apps) > 30:
            raise SettingsError("monitored_apps must be a list of at most 30 app names")
        clean = []
        for a in apps:
            if not isinstance(a, str) or not a.strip() or len(a) > 60:
                raise SettingsError("each monitored app must be a name of 1-60 characters")
            if a.strip().lower() not in [c.lower() for c in clean]:
                clean.append(a.strip())
        out["monitored_apps"] = clean

    if "retention_days" in raw:
        d = raw["retention_days"]
        if not isinstance(d, int) or isinstance(d, bool) or not 1 <= d <= server_retention_days:
            raise SettingsError(f"retention_days must be between 1 and {server_retention_days}")
        out["retention_days"] = d
    out["retention_days"] = min(int(out["retention_days"] or server_retention_days), server_retention_days)

    if "checkins_enabled" in raw:
        out["checkins_enabled"] = bool(raw["checkins_enabled"])

    if "school_hours" in raw:
        sh = raw["school_hours"]
        if not isinstance(sh, dict):
            raise SettingsError("school_hours must be an object")
        out["school_hours"] = _clean_school_hours({**out["school_hours"], **sh}, strict=True)

    for key in ("catchup_push", "health_alerts", "weekly_summary"):
        if key in raw:
            out[key] = bool(raw[key])

    if "weekly_day" in raw:
        d = raw["weekly_day"]
        if not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6:
            raise SettingsError("weekly_day must be a whole number 0-6 (0 = Monday, 6 = Sunday)")
        out["weekly_day"] = d
    if not isinstance(out.get("weekly_day"), int) or isinstance(out["weekly_day"], bool) \
            or not 0 <= out["weekly_day"] <= 6:
        out["weekly_day"] = 6          # stored junk: back to Sunday

    # "Urgent only" without a summary would hide medium alerts until the guardian opens the app.
    if out["push_mode"] == "urgent_only":
        out["daily_digest"] = True
    return out


def _clean_school_hours(merged: dict, strict: bool) -> dict:
    """strict=False (stored data): fall back to defaults instead of raising."""
    d = default_settings()["school_hours"]
    try:
        for k in ("start", "end"):
            if not isinstance(merged.get(k), str) or not _HHMM.match(merged[k]):
                raise SettingsError(f"school_hours.{k} must be HH:MM (24h)")
        if merged["start"] >= merged["end"]:
            raise SettingsError("school_hours.start must be before school_hours.end")
        days = merged.get("days")
        if not isinstance(days, list) or not days or any(
                not isinstance(x, int) or isinstance(x, bool) or not 0 <= x <= 6 for x in days):
            raise SettingsError("school_hours.days must be a non-empty list of 0-6 (0 = Monday)")
    except SettingsError:
        if strict:
            raise
        return dict(d)
    return {"enabled": bool(merged.get("enabled")), "days": sorted(set(days)),
            "start": merged["start"], "end": merged["end"],
            "hold_pushes": bool(merged.get("hold_pushes"))}


# ── which apps ────────────────────────────────────────────────────────────────

def should_monitor_app(source_app, settings: dict) -> bool:
    apps = settings.get("monitored_apps") or []
    if not apps:
        return True
    return bool(source_app) and source_app.strip().lower() in {a.lower() for a in apps}


# ── the verdict after the family's sensitivity ───────────────────────────────

def apply_policy(result: dict, settings: dict) -> dict:
    """result is classifier.classify() output. Returns
       {"store": bool, "flagged": [...], "severity": int, "borderline": bool, "scores": {...}}
    borderline = only "high"-sensitivity categories fired: stored at severity 1, never pushed."""
    sens = settings.get("sensitivity") or {}
    probs = result.get("categories") or {}
    flagged_in = list(result.get("flagged") or [])

    kept = []
    for c in flagged_in:
        level = sens.get(c, "normal")
        if level == "off" and c not in NEVER_OFF:
            continue
        if level == "low" and float(probs.get(c, 1.0)) < LOW_SENSITIVITY_MIN:
            continue
        kept.append(c)

    if kept:
        if kept == flagged_in:
            severity = int(result.get("severity") or 0) or max(BASE_SEVERITY.get(c, 2) for c in kept)
        else:
            severity = max(BASE_SEVERITY.get(c, 2) for c in kept)
        scores = {c: round(float(probs[c]), 3) for c in kept if c in probs}
        return {"store": True, "flagged": kept, "severity": severity, "borderline": False,
                "scores": scores}

    borderline = sorted(
        (c for c, p in probs.items()
         if c not in flagged_in and sens.get(c, "normal") == "high" and float(p) >= HIGH_SENSITIVITY_MIN),
        key=lambda c: -float(probs[c]))
    if borderline:
        return {"store": True, "flagged": borderline, "severity": 1, "borderline": True,
                "scores": {c: round(float(probs[c]), 3) for c in borderline}}
    return {"store": False, "flagged": [], "severity": int(result.get("severity") or 0),
            "borderline": False, "scores": {}}


# ── when to push ──────────────────────────────────────────────────────────────

def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def in_quiet_hours(now_utc: datetime, settings: dict) -> bool:
    qh = settings.get("quiet_hours") or {}
    if not qh.get("enabled"):
        return False
    start, end = _hhmm(qh.get("start", "22:00")), _hhmm(qh.get("end", "07:00"))
    if start == end:
        return False
    t = local_time(now_utc, settings.get("timezone"), settings.get("utc_offset_minutes", 0)).time()
    if start < end:
        return start <= t < end
    return t >= start or t < end        # wraps midnight, e.g. 22:00-07:00


def in_school_hours(now_utc: datetime, settings: dict) -> bool:
    sh = settings.get("school_hours") or {}
    if not sh.get("enabled"):
        return False
    local = local_time(now_utc, settings.get("timezone"), settings.get("utc_offset_minutes", 0))
    if local.weekday() not in (sh.get("days") or []):
        return False
    return _hhmm(sh.get("start", "08:00")) <= local.time() < _hhmm(sh.get("end", "14:00"))


def hold_reason(now_utc: datetime, settings: dict):
    """'quiet_hours' / 'school_hours' when non-urgent pushes are held right now, else None."""
    if in_quiet_hours(now_utc, settings):
        return "quiet_hours"
    if (settings.get("school_hours") or {}).get("hold_pushes") and in_school_hours(now_utc, settings):
        return "school_hours"
    return None


def push_decision(severity: int, borderline: bool, settings: dict, now_utc: datetime,
                  recent_push: bool) -> str:
    """'now'      push immediately
       'cooldown' a push for this child+app went out a few minutes ago
       'deferred' quiet/school hours, urgent-only or borderline: it waits for the catch-up
                  push, the app or the daily summary"""
    if borderline:
        return "deferred"
    if severity >= 3:
        return "now"
    if settings.get("push_mode") == "urgent_only" or hold_reason(now_utc, settings):
        return "deferred"
    return "cooldown" if recent_push else "now"


def catchup_due(now_utc: datetime, settings: dict) -> bool:
    """A catch-up push may go out now: the family wants it, is not in urgent-only mode
    (that relies on the daily summary) and nothing is holding pushes at this moment."""
    return (bool(settings.get("catchup_push", True)) and settings.get("push_mode") != "urgent_only"
            and hold_reason(now_utc, settings) is None)


WEEKLY_GRACE_HOURS = 36   # quiet hours / a sleeping server may push the weekly summary this late


def weekly_moment(now_utc: datetime, settings: dict) -> datetime:
    """This week's summary time: the latest weekly_day at digest_hour:00 local time that is
    not after now (aware, in the family's zone)."""
    tz, off = settings.get("timezone"), settings.get("utc_offset_minutes", 0)
    now_local = local_time(now_utc, tz, off)
    back = (now_local.weekday() - int(settings.get("weekly_day", 6))) % 7
    day = (now_local - timedelta(days=back)).date()
    hour = int(settings.get("digest_hour", 19))

    def at(d):
        # a ZoneInfo gives that day's own offset (DST); a fixed offset is the same every day
        return datetime(d.year, d.month, d.day, hour, tzinfo=now_local.tzinfo)
    moment = at(day)
    if moment > now_local:
        moment = at(day - timedelta(days=7))
    return moment


def weekly_due(now_utc: datetime, settings: dict, last_weekly_at) -> bool:
    """The weekly summary may go out now: it is switched on, this week's moment has come
    (within WEEKLY_GRACE_HOURS), it was not sent since, and no quiet/school hours hold pushes."""
    if not settings.get("weekly_summary"):
        return False
    moment = weekly_moment(now_utc, settings)
    if now_utc - moment > timedelta(hours=WEEKLY_GRACE_HOURS):
        return False
    if last_weekly_at is not None and last_weekly_at >= moment:
        return False
    return hold_reason(now_utc, settings) is None


def digest_due(now_utc: datetime, settings: dict, last_digest_at) -> bool:
    """Once a day, at or after digest_hour local time."""
    if not settings.get("daily_digest"):
        return False
    tz, off = settings.get("timezone"), settings.get("utc_offset_minutes", 0)
    now_local = local_time(now_utc, tz, off)
    if now_local.hour < int(settings.get("digest_hour", 19)):
        return False
    if last_digest_at is None:
        return True
    return local_time(last_digest_at, tz, off).date() < now_local.date()
