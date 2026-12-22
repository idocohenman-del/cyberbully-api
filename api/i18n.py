"""Hebrew for the text the server writes for people (pushes, explanations, coach, reports).

English stays the default and the fallback. Every English sentence the app can show is a
template; HE maps that exact English template to its Hebrew one, with the same {named}
placeholders (tests/test_i18n.py checks both). A template missing from HE is sent in
English, never as an error.

  t(lang, "{name}'s phone ...", name=name)

Where the language comes from:
  * HTTP responses: the request's Accept-Language header (get_lang dependency);
  * pushes: the recipient's stored users.language ("en"/"he"), set by PUT /auth/fcm-token
    (body `language`, else Accept-Language) and on login. None = English.

Not translated on purpose: category keys, enum values, ids, log lines and HTTPException
details (the app maps those itself).
"""
from fastapi import Request

SUPPORTED = ("en", "he")
DEFAULT = "en"


def normalize(lang) -> str:
    """'he', 'he-IL', 'iw' -> 'he'; anything else (None, 'en-US', 'fr', junk) -> 'en'."""
    if not isinstance(lang, str):
        return DEFAULT
    base = lang.strip().lower().replace("_", "-").split("-")[0]
    return "he" if base in ("he", "iw") else DEFAULT


def lang_from_header(accept_language) -> str:
    """The first supported language in an Accept-Language header, else English.
    Order counts, not q-values: phones send their preferred language first."""
    if not accept_language or not isinstance(accept_language, str):
        return DEFAULT
    for part in accept_language.split(","):
        tag = part.split(";")[0].strip().lower().replace("_", "-").split("-")[0]
        if tag in ("he", "iw"):
            return "he"
        if tag == "en":
            return "en"
    return DEFAULT


def header_lang(request: Request):
    """FastAPI dependency: 'en'/'he' from Accept-Language, or None when the header is absent
    (so callers can tell "no preference sent" from "English")."""
    value = request.headers.get("accept-language") if request is not None else None
    return lang_from_header(value) if value else None


def get_lang(request: Request) -> str:
    """FastAPI dependency: the response language for this request ('en' or 'he')."""
    return header_lang(request) or DEFAULT


def user_lang(user) -> str:
    """The stored push language of a user (None/unknown -> 'en')."""
    return normalize(getattr(user, "language", None))


def t(lang, en_template: str, **kw) -> str:
    """The template in `lang` (English when lang is not 'he' or the Hebrew is missing),
    then .format(**kw). Without kw the template is returned as is."""
    s = HE.get(en_template, en_template) if lang == "he" else en_template
    return s.format(**kw) if kw else s


def localized(title, body=None):
    """Push text as a function of the language. `title` is either a callable
    lang -> (title, body) or a plain string (then the same title/body for everyone)."""
    if callable(title):
        return title
    return lambda lang: (title, body)


# Category display names (the keys stay English everywhere else).
CATEGORY_HE = {
    "insult": "עלבון", "exclusion": "הדרה", "threat": "איום", "sexual": "תוכן מיני",
    "self_harm": "פגיעה עצמית", "identity_hate": "שנאה על רקע זהות", "bullying": "בריונות",
}


def category_name(lang, cat: str) -> str:
    if lang == "he" and cat in CATEGORY_HE:
        return CATEGORY_HE[cat]
    return (cat or "").replace("_", " ")


HE: dict = {}
