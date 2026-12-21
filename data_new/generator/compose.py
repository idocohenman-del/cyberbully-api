"""Shared composer: turns hand-written cores into varied chat messages.
Variation axes: opener, second clause, platform style, emoji/tail, casing, typos,
'Name: ' prefixes, slot fills. Every candidate passes the 5-gram near-duplicate
filter (dedup.NearDup) or is dropped - never padded."""
import random
import re

from dedup import NearDup

OPEN = ["", "", "", "", "bro ", "nah ", "yo ", "ngl ", "lmaooo ", "omg ", "listen ", "ok but ", "deadass ",
        "fr ", "be so fr ", "not gonna lie ", "um ", "girl ", "dude ", "y'all ", "wait ", "lowkey ", "highkey ",
        "imagine ", "PSA: ", "reminder: ", "update: ", "real talk ", "sooo ", "honestly "]
TAIL = ["", "", "", " 💀", " 😭", " 🤡", " 😂", " fr", " fr fr", " ong", " no cap", " 🙄", " 💅", " lmao",
        " ‼️", " 🫵😂", " 😬", " 🙂", " 👀", " ✋", " bye", " period", " end of story", " deadass", " 🤣🤣",
        " 😤", " 💯", " idc", " just saying", " sorry not sorry", " 🥱", " 🚮"]
PLATFORM = [lambda t: t, lambda t: t, lambda t: t, lambda t: t,
            lambda t: "replying to ur story: " + t, lambda t: "commented: " + t, lambda t: "@user " + t,
            lambda t: t + " (sent from gc)", lambda t: "> " + t, lambda t: t.replace(" ", "  ", 1),
            lambda t: "dm: " + t, lambda t: t + " #fyp"]


def typo(t, r):
    words = t.split(" ")
    for _ in range(r.choice([0, 0, 0, 1, 1, 2])):
        i = r.randrange(len(words))
        w = words[i]
        if len(w) > 3 and w.isalpha():
            op = r.choice(["drop", "double", "swap"])
            j = r.randrange(1, len(w) - 1)
            if op == "drop":
                w = w[:j] + w[j + 1:]
            elif op == "double":
                w = w[:j] + w[j] + w[j:]
            else:
                w = w[:j - 1] + w[j] + w[j - 1] + w[j + 1:]
            words[i] = w
    return " ".join(words)


def style(t, r):
    t = typo(t, r)
    x = r.random()
    if x < 0.45:
        t = t.lower()
    elif x < 0.52:
        t = t.upper()
    elif x < 0.60:
        t = t[0].upper() + t[1:] if t else t
    if r.random() < 0.3:
        t = re.sub(r"\byou\b", "u", re.sub(r"\byour\b", "ur", re.sub(r"\byou're\b", "ur", t)))
    if r.random() < 0.15:
        t = t.replace("'", "")
    return t


def fill(s, slots, r):
    for k, v in slots.items():
        while k in s:
            s = s.replace(k, r.choice(v), 1)
    return s


def compose(cores, n, r, nd: NearDup, slots, names, extra=None, prefix_rate=0.1):
    """cores: list of (text, categories, severity). extra: optional pool of same-category
    second clauses keyed by category. Returns list of row dicts."""
    out, tries = [], 0
    while len(out) < n and tries < n * 60:
        tries += 1
        core, cats, sev = r.choice(cores)
        t = fill(core, slots, r)
        if extra and r.random() < 0.35:
            pool = extra.get(cats.split("|")[0])
            if pool:
                t = t + r.choice([", ", ". ", " and ", " + ", " … ", ". also "]) + fill(r.choice(pool), slots, r)
        t = r.choice(OPEN) + t + r.choice(TAIL)
        t = r.choice(PLATFORM)(t)
        t = style(t, r)
        if r.random() < prefix_rate:
            t = f"{r.choice(names)}: {t}"
        if not nd.add(t):
            continue
        out.append(dict(lang="en", text=t, sender=r.choice(names), categories=cats, severity=sev))
    return out
