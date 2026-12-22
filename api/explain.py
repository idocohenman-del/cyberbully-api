"""'Explain this alert' in plain language for a guardian.

Pure Python, unit-tested in tests/test_explain.py. Uses only what is stored on the
alert (categories, per-category scores, severity, repeat flag); it does not re-run
the model and does not quote the message.
"""
from .i18n import category_name, t
from .predictor import BASE_SEVERITY

DESCRIPTIONS = {
    "insult": "Name-calling or mocking: words meant to put your child down.",
    "exclusion": "Leaving your child out on purpose, e.g. 'nobody wants you here' or removing them from a group.",
    "threat": "A threat of harm, now or later, to your child or someone close to them.",
    "sexual": "Sexual comments, requests or pressure. This is never OK toward a child.",
    "self_harm": "Pressure toward self-harm, e.g. telling your child to hurt themselves.",
    "identity_hate": "Attacks on who your child is: religion, origin, gender, disability, looks.",
    "bullying": "A message the older model scored as bullying (it does not tell the kind).",
}

SUGGESTIONS = {
    "insult": "Ask your child how the conversation made them feel, without judging. One insult among friends can be banter; a pattern is not.",
    "exclusion": "Being left out hurts as much as insults. Ask about the group and whether this keeps happening.",
    "threat": "Talk to your child today. If the threat is specific (a place, a time, a weapon), contact the school or the police.",
    "sexual": "Reassure your child they did nothing wrong. Keep evidence (screenshots), block the sender, and report it to the platform; if an adult is involved, contact the police.",
    "self_harm": "Check in with your child now and calmly. If you are worried about their safety, contact a professional or emergency services.",
    "identity_hate": "Let your child know the problem is the sender, not them. Report the account to the platform and, if it is a classmate, to the school.",
    "bullying": "Ask your child about the conversation and whether it keeps happening.",
}

CAVEAT = ("This is an automatic assessment from a single message notification. It can be wrong, "
          "and it does not see the whole conversation. If it is a false alarm, mark it so: that "
          "helps improve the model.")


def confidence_word(score, lang: str = "en") -> str:
    if score is None:
        return t(lang, "flagged")
    s = float(score)
    if s >= 0.9:
        return t(lang, "very likely")
    if s >= 0.7:
        return t(lang, "likely")
    return t(lang, "possible")


def severity_label(sev: int, lang: str = "en") -> str:
    return t(lang, {3: "High risk", 2: "Medium risk", 1: "Low risk"}.get(int(sev or 0), "Low risk"))


def explain_alert(alert: dict, lang: str = "en") -> dict:
    """alert: categories (list), scores ({cat: p} or {}), severity, repeated, prob_bully,
    source_app, sender, status, id. `lang`: 'en' (default) or 'he' for the text fields;
    category keys stay English."""
    cats = [c for c in (alert.get("categories") or []) if c] or ["bullying"]
    scores = alert.get("scores") or {}
    severity = int(alert.get("severity") or 2)
    repeated = bool(alert.get("repeated"))

    fired = []
    for c in cats:
        score = scores.get(c)
        if score is None and len(cats) == 1:
            score = alert.get("prob_bully")
        fired.append({
            "category": c,
            "description": t(lang, DESCRIPTIONS.get(c, "A category of harmful content.")),
            "confidence": confidence_word(score, lang),
            "score": round(float(score), 2) if score is not None else None,
        })
    fired.sort(key=lambda f: -(f["score"] or 0))

    reasons = []
    base = max((BASE_SEVERITY.get(c, 2) for c in cats), default=2)
    if severity <= 1:
        reasons.append(t(lang, "The message was borderline: you see it because sensitivity is set to "
                               "'high' for this category. It did not send a notification."))
    elif base >= 3:
        worst = next(c for c in cats if BASE_SEVERITY.get(c, 2) >= 3)
        reasons.append(t(lang, "'{category}' is always treated as high risk.",
                         category=category_name(lang, worst)))
    else:
        reasons.append(t(lang, "Insults, exclusion and hate speech start as medium risk."))
    if repeated:
        reasons.append(t(lang, "The same sender sent several harmful messages to your child within "
                               "24 hours, so the risk was raised."))
    if severity >= 3:
        reasons.append(t(lang, "High-risk alerts are always sent to you straight away, even during quiet hours."))

    top = fired[0]
    app = alert.get("source_app") or t(lang, "a messaging app")
    kw = {"app": app, "category": category_name(lang, top["category"]), "confidence": top["confidence"]}
    if alert.get("sender"):
        headline = t(lang, "A message from {sender} on {app} looks like {category} ({confidence}).",
                     sender=alert["sender"], **kw)
    else:
        headline = t(lang, "A message on {app} looks like {category} ({confidence}).", **kw)

    suggestions = []
    for c in cats:
        s = SUGGESTIONS.get(c)
        if s and t(lang, s) not in suggestions:
            suggestions.append(t(lang, s))
    if repeated:
        suggestions.append(t(lang, "Because this sender keeps going, consider blocking them and keeping screenshots."))

    return {
        "alert_id": alert.get("id"),
        "headline": headline,
        "categories": fired,
        "severity": {"level": severity, "label": severity_label(severity, lang), "reasons": reasons},
        "suggestions": suggestions[:4],
        "caveat": t(lang, CAVEAT),
    }
