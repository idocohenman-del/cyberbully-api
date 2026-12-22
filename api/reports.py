"""Summaries for guardians: daily digest, weekly wellbeing report, per-sender trends.

Pure Python over plain dicts, unit-tested in tests/test_reports.py. Nothing here
ever reads or returns message text: only counts, categories, apps and dates.

An alert dict has: child_id, categories (list), severity, timestamp (aware UTC),
source_app, sender, sender_key, status, repeated.
A check-in dict has: child_id, initiator, response, created_at.
"""
from collections import Counter, defaultdict
from datetime import timedelta

from .i18n import t
from .insights import band_label, band_of
from .timeutil import as_utc, local_time

LABELS = {
    "insult": "insults", "exclusion": "exclusion", "threat": "threats",
    "sexual": "sexual harassment", "self_harm": "self-harm pressure",
    "identity_hate": "hate speech", "bullying": "bullying",
}


def label(cat: str, lang: str = "en") -> str:
    return t(lang, LABELS[cat]) if cat in LABELS else cat.replace("_", " ")


def _counts_phrase(counter: Counter, limit: int = 3, lang: str = "en") -> str:
    parts = [f"{n} {label(c, lang)}" for c, n in counter.most_common(limit)]
    return ", ".join(parts)


def trend(current: int, previous: int) -> str:
    """'new' (nothing before), 'up', 'down' or 'steady' (within 20% or +-1)."""
    if previous == 0:
        return "new" if current > 0 else "steady"
    if abs(current - previous) <= max(1, round(previous * 0.2)):
        return "steady"
    return "up" if current > previous else "down"


# ── daily digest ──────────────────────────────────────────────────────────────

def build_digest(alerts: list, names: dict, settings: dict = None, lang: str = "en") -> dict:
    """One summary for the family. names = {child_id: first_name}.
    With `settings` (and alert timestamps), Round 3 adds when the alerts arrived
    (school hours / late at night), which is the part a guardian can act on.
    `lang` = the language of title/body/first_name fallback ('en' or 'he')."""
    by_child = defaultdict(list)
    for a in alerts:
        by_child[a["child_id"]].append(a)
    children = []
    for cid, items in by_child.items():
        cats = Counter(c for a in items for c in (a.get("categories") or []))
        children.append({
            "child_id": cid,
            "first_name": names.get(cid) or t(lang, "Your child"),
            "alerts": len(items),
            "high": sum(1 for a in items if (a.get("severity") or 0) >= 3),
            "unseen": sum(1 for a in items if (a.get("status") or "new") == "new"),
            "by_category": dict(cats),
        })
    children.sort(key=lambda c: (-c["high"], -c["alerts"]))
    total = sum(c["alerts"] for c in children)
    if total == 0:
        title, body = t(lang, "Daily summary"), t(lang, "No alerts today.")
    else:
        lines = []
        for c in children[:3]:
            cats = Counter(c["by_category"])
            line = (t(lang, "{name}: 1 alert", name=c["first_name"]) if c["alerts"] == 1 else
                    t(lang, "{name}: {n} alerts", name=c["first_name"], n=c["alerts"]))
            lines.append(line + (f" ({_counts_phrase(cats, lang=lang)})" if cats else ""))
        title = (t(lang, "Daily summary: 1 alert") if total == 1 else
                 t(lang, "Daily summary: {n} alerts", n=total))
        body = "; ".join(lines)
    by_band = Counter()
    if settings is not None:
        for a in alerts:
            if a.get("timestamp") is not None:
                by_band[band_of(a["timestamp"], settings)] += 1
        when = []
        if by_band.get("school"):
            when.append(t(lang, "{n} during school hours", n=by_band["school"]))
        late = by_band.get("late", 0) + by_band.get("night", 0)
        if late:
            when.append(t(lang, "{n} after 22:00", n=late))
        if total and when:
            body = f"{body}. {', '.join(when)}"
    return {"total": total, "children": children, "title": title, "body": body[:240],
            "by_band": dict(by_band), "band_labels": {b: band_label(b, lang) for b in by_band}}


# ── weekly wellbeing report ──────────────────────────────────────────────────

def wellbeing_report(alerts: list, checkins: list, names: dict, start, end, days: int,
                     tz_name: str = None, offset_minutes: int = 0, child_ids=None, lang: str = "en") -> dict:
    """alerts/checkins may span [start - days, end]; the earlier half is the comparison period."""
    start, end = as_utc(start), as_utc(end)
    prev_start = start - timedelta(days=days)
    ids = list(child_ids) if child_ids is not None else sorted(names)
    out = []
    for cid in ids:
        cur = [a for a in alerts if a["child_id"] == cid and start <= as_utc(a["timestamp"]) < end]
        prev = [a for a in alerts if a["child_id"] == cid and prev_start <= as_utc(a["timestamp"]) < start]
        cks = [k for k in checkins if k["child_id"] == cid and start <= as_utc(k["created_at"]) < end]

        cats = Counter(c for a in cur for c in (a.get("categories") or []))
        sev = Counter(str(min(3, max(1, a.get("severity") or 2))) for a in cur)
        apps = Counter((a.get("source_app") or "Unknown") for a in cur)
        senders = Counter(a.get("sender_key") for a in cur if a.get("sender_key"))
        per_day = Counter(local_time(as_utc(a["timestamp"]), tz_name, offset_minutes).date().isoformat()
                          for a in cur)
        # [start, end) touches days + 1 local dates (partial first and last day), so walk every
        # local date from start's through end's (today) — otherwise today's alerts are dropped.
        # The partial first day is dropped when empty so the usual series stays `days` long;
        # sum(by_day) always equals alerts_total.
        first = local_time(start, tz_name, offset_minutes).date()
        last = local_time(end - timedelta(microseconds=1), tz_name, offset_minutes).date()
        day_list = [{"date": (first + timedelta(days=i)).isoformat(),
                     "alerts": per_day.get((first + timedelta(days=i)).isoformat(), 0)}
                    for i in range((last - first).days + 1)]
        if len(day_list) > days and day_list[0]["alerts"] == 0:
            day_list = day_list[1:]
        reviewed = [a for a in cur if (a.get("status") or "new") in ("resolved", "false_positive")]
        fp = sum(1 for a in cur if a.get("status") == "false_positive")
        help_req = sum(1 for k in cks if k.get("response") == "help")
        sent = [k for k in cks if k.get("initiator") == "guardian"]
        answered = sum(1 for k in sent if k.get("response"))
        tr = trend(len(cur), len(prev))

        report = {
            "child_id": cid,
            "first_name": names.get(cid) or t(lang, "Child"),
            "alerts_total": len(cur),
            "previous_period_total": len(prev),
            "trend": tr,
            "by_category": dict(cats),
            "by_severity": {k: sev.get(k, 0) for k in ("1", "2", "3")},
            "by_day": day_list,
            "top_apps": [{"app": a, "alerts": n} for a, n in apps.most_common(3)],
            "distinct_senders": len(senders),
            "repeat_senders": sum(1 for n in senders.values() if n >= 3),
            "reviewed": len(reviewed),
            "false_positives": fp,
            "help_requests": help_req,
            "checkins_sent": len(sent),
            "checkins_answered": answered,
            "ok_signals": sum(1 for k in cks if k.get("response") == "ok"),
        }
        report["summary"] = _summary_lines(report, days, lang)
        out.append(report)
    return {"period": {"start": start.isoformat(), "end": end.isoformat(), "days": days},
            "children": out}


def _summary_lines(r: dict, days: int, lang: str = "en") -> list:
    name, n = r["first_name"], r["alerts_total"]
    period = t(lang, "this week") if days == 7 else t(lang, "in the last {days} days", days=days)
    lines = []
    if n == 0:
        lines.append(t(lang, "No harmful messages were detected for {name} {period}.", name=name, period=period))
    else:
        cats = Counter(r["by_category"])
        if n == 1:
            tmpl = ("{name} received 1 flagged message {period}, mostly {cats}." if cats else
                    "{name} received 1 flagged message {period}.")
        else:
            tmpl = ("{name} received {n} flagged messages {period}, mostly {cats}." if cats else
                    "{name} received {n} flagged messages {period}.")
        kw = {"name": name, "period": period}
        if n != 1:
            kw["n"] = n
        if cats:
            kw["cats"] = _counts_phrase(cats, 2, lang)
        lines.append(t(lang, tmpl, **kw))
        if r["by_severity"]["3"]:
            hi = r["by_severity"]["3"]
            lines.append(t(lang, "1 was high risk (threats, sexual content, self-harm pressure or a "
                                 "sender who kept going).") if hi == 1 else
                         t(lang, "{n} were high risk (threats, sexual content, self-harm pressure or a "
                                 "sender who kept going).", n=hi))
    if r["trend"] == "up":
        lines.append(t(lang, "That is more than the period before ({n}).", n=r["previous_period_total"]))
    elif r["trend"] == "down":
        lines.append(t(lang, "That is fewer than the period before ({n}). A good sign.",
                       n=r["previous_period_total"]))
    if r["repeat_senders"]:
        rs = r["repeat_senders"]
        lines.append(t(lang, "1 sender sent several harmful messages: worth a calm conversation.") if rs == 1 else
                     t(lang, "{n} senders sent several harmful messages: worth a calm conversation.", n=rs))
    if r["help_requests"]:
        h = r["help_requests"]
        lines.append(t(lang, "{name} asked for help 1 time.", name=name) if h == 1 else
                     t(lang, "{name} asked for help {n} times.", name=name, n=h))
    if r["checkins_sent"]:
        lines.append(t(lang, "{name} answered {answered} of {sent} check-ins.", name=name,
                       answered=r["checkins_answered"], sent=r["checkins_sent"]))
    if n and r["false_positives"]:
        lines.append(t(lang, "You marked {n} as a false alarm; that feedback helps improve the model.",
                       n=r["false_positives"]))
    return lines


# ── per-sender trends ────────────────────────────────────────────────────────

def sender_stats(alerts: list, now, names: dict = None, limit: int = 50, lang: str = "en") -> list:
    """Who keeps sending harmful messages. Trend = last 7 days vs the 7 before."""
    now = as_utc(now)
    week, two_weeks = now - timedelta(days=7), now - timedelta(days=14)
    groups = defaultdict(list)
    for a in alerts:
        if a.get("sender_key"):
            groups[(a["child_id"], a["sender_key"])].append(a)
    out = []
    for (cid, key), items in groups.items():
        items.sort(key=lambda a: as_utc(a["timestamp"]))
        last7 = sum(1 for a in items if as_utc(a["timestamp"]) >= week)
        prev7 = sum(1 for a in items if two_weeks <= as_utc(a["timestamp"]) < week)
        cats = Counter(c for a in items for c in (a.get("categories") or []))
        out.append({
            "sender": items[-1].get("sender") or key,
            "child_id": cid,
            "child_first_name": (names or {}).get(cid) or t(lang, "Child"),
            "alerts": len(items),
            "last_7_days": last7,
            "previous_7_days": prev7,
            "trend": trend(last7, prev7),
            "max_severity": max((a.get("severity") or 2) for a in items),
            "by_category": dict(cats),
            "first_seen": as_utc(items[0]["timestamp"]).isoformat(),
            "last_seen": as_utc(items[-1]["timestamp"]).isoformat(),
        })
    out.sort(key=lambda s: (-s["max_severity"], -s["last_7_days"], -s["alerts"]))
    return out[:limit]
