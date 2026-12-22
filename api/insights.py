"""Per-app and time-of-day risk insights for guardians (Round 3).

"Most alerts come from Instagram after 22:00" is something a guardian can act on
(a phone-free bedroom, a talk about one group chat). Pure Python over plain alert
dicts, unit-tested in tests/test_round3_logic.py. Never reads or returns message text
or sender names: only apps, categories, severity and the alert's time.

An alert dict has: timestamp (aware UTC), source_app, categories (list), severity, status.
"""
from collections import Counter, defaultdict
from datetime import time

from .i18n import t
from .timeutil import as_utc, local_time

# Time bands in the family's local time. "school" replaces morning/afternoon on school
# days when the family has set school hours.
BANDS = ("night", "morning", "school", "afternoon", "evening", "late")
BAND_LABELS = {
    "night": "late at night (00:00-06:00)",
    "morning": "in the morning (06:00-12:00)",
    "school": "during school hours",
    "afternoon": "in the afternoon (12:00-18:00)",
    "evening": "in the evening (18:00-22:00)",
    "late": "after 22:00",
}


def band_label(band: str, lang: str = "en") -> str:
    return t(lang, BAND_LABELS[band])


DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MIN_FOR_PATTERN = 3       # below this, saying "most alerts come from..." is noise


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def _local(ts, settings: dict):
    return local_time(as_utc(ts), (settings or {}).get("timezone"),
                      (settings or {}).get("utc_offset_minutes", 0))


def band_of(ts, settings: dict = None) -> str:
    """Which time band an alert falls in, in the family's local time."""
    loc = _local(ts, settings or {})
    sh = (settings or {}).get("school_hours") or {}
    if sh.get("enabled") and loc.weekday() in (sh.get("days") or []):
        try:
            if _hhmm(sh.get("start", "08:00")) <= loc.time() < _hhmm(sh.get("end", "14:00")):
                return "school"
        except (ValueError, AttributeError):
            pass
    h = loc.hour
    if h < 6:
        return "night"
    if h < 12:
        return "morning"
    if h < 18:
        return "afternoon"
    if h < 22:
        return "evening"
    return "late"


def is_late(band: str) -> bool:
    return band in ("late", "night")


def _pct(n: int, total: int) -> int:
    return round(100 * n / total) if total else 0


def risk_insights(alerts: list, settings: dict = None, days: int = 30, now=None, lang: str = "en") -> dict:
    """Patterns by app, time band, hour and weekday. False alarms are left out."""
    settings = settings or {}
    rows = [a for a in alerts if (a.get("status") or "new") != "false_positive"]
    total = len(rows)

    by_app = defaultdict(list)
    band_count = Counter()
    hours = [0] * 24
    heat = [[0] * len(BANDS) for _ in DAY_NAMES]
    weekday_count = Counter()
    for a in rows:
        app = (a.get("source_app") or "").strip() or t(lang, "Unknown app")
        b = band_of(a["timestamp"], settings)
        loc = _local(a["timestamp"], settings)
        by_app[app].append((a, b))
        band_count[b] += 1
        hours[loc.hour] += 1
        heat[loc.weekday()][BANDS.index(b)] += 1
        weekday_count[loc.weekday()] += 1

    apps = []
    for app, items in by_app.items():
        bands = Counter(b for _, b in items)
        cats = Counter(c for a, _ in items for c in (a.get("categories") or []))
        peak_band, peak_n = bands.most_common(1)[0]
        late = sum(n for b, n in bands.items() if is_late(b))
        apps.append({
            "app": app,
            "alerts": len(items),
            "share": _pct(len(items), total),
            "high": sum(1 for a, _ in items if (a.get("severity") or 0) >= 3),
            "by_category": dict(cats),
            "top_category": cats.most_common(1)[0][0] if cats else None,
            "by_band": {b: bands.get(b, 0) for b in BANDS if bands.get(b)},
            "peak_band": peak_band,
            "peak_band_share": _pct(peak_n, len(items)),
            "late_share": _pct(late, len(items)),
        })
    apps.sort(key=lambda x: (-x["alerts"], -x["high"], x["app"].lower()))

    out = {
        "days": days,
        "total": total,
        "apps": apps,
        "bands": [{"band": b, "label": band_label(b, lang), "alerts": band_count.get(b, 0)}
                  for b in BANDS if b != "school" or (settings.get("school_hours") or {}).get("enabled")],
        "by_hour": hours,
        "heatmap": {"days": list(DAY_NAMES), "bands": list(BANDS), "counts": heat},
        "late_share": _pct(band_count["late"] + band_count["night"], total),
        "school_share": _pct(band_count["school"], total),
    }
    out["insights"] = _lines(out, weekday_count, settings, lang)
    return out


def _lines(r: dict, weekday_count: Counter, settings: dict, lang: str = "en") -> list:
    total = r["total"]
    if total == 0:
        return [t(lang, "No harmful messages in this period. Nothing to see here, which is good news.")]
    if total < MIN_FOR_PATTERN:
        return [t(lang, "Only 1 alert in this period: not enough to see a pattern.") if total == 1 else
                t(lang, "Only {n} alerts in this period: not enough to see a pattern.", n=total)]
    lines = []
    top = r["apps"][0]
    if len(r["apps"]) == 1 or top["share"] >= 50:
        most = len(r["apps"]) > 1
        if top["peak_band_share"] >= 50 and top["alerts"] >= MIN_FOR_PATTERN:
            tmpl = ("Most alerts come from {app}, mostly {band} ({share}%)." if most else
                    "All alerts come from {app}, mostly {band} ({share}%).")
            lines.append(t(lang, tmpl, app=top["app"], band=band_label(top["peak_band"], lang),
                           share=top["share"]))
        else:
            tmpl = "Most alerts come from {app} ({share}%)." if most else "All alerts come from {app} ({share}%)."
            lines.append(t(lang, tmpl, app=top["app"], share=top["share"]))
    else:
        names = ", ".join(a["app"] for a in r["apps"][:3])
        lines.append(t(lang, "Alerts are spread across apps ({names}); no single app stands out.", names=names))

    if r["late_share"] >= 40:
        lines.append(t(lang, "{pct}% arrive after 22:00 or overnight, when a child is often alone "
                             "with the phone. A phone-free bedtime can help.", pct=r["late_share"]))
    if r["school_share"] >= 30:
        lines.append(t(lang, "{pct}% arrive during school hours: the school may want to know, "
                             "especially if it involves classmates.", pct=r["school_share"]))
    worst = max(r["apps"], key=lambda a: (a["high"], a["alerts"]))
    if worst["high"] and worst["app"] != top["app"]:
        lines.append(t(lang, "The most serious alerts come from {app} ({n} high risk).",
                       app=worst["app"], n=worst["high"]))
    if weekday_count:
        weekend = sum(weekday_count.get(d, 0) for d in (4, 5))      # Fri-Sat (Israeli weekend)
        weekdays = total - weekend
        if total >= 6 and weekend / 2 > 1.5 * (weekdays / 5):
            lines.append(t(lang, "Weekends (Friday-Saturday) are noticeably busier than school days."))
    return lines[:4]
