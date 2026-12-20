"""
Deterministic, high-precision relabelling of PUBLIC "positive" rows into the
six categories. Public datasets only say "toxic / not toxic"; mapping every
positive to 'insult' teaches the model that threats, self-harm pressure and
sexual harassment are just insults (and they get the wrong severity).

relabel(text, source_cat) -> list of categories, [] = drop the row.

Rules only ADD categories when a clear pattern is present. A positive row that
is only untargeted swearing ("fuck yeah", "shit happens") is dropped: it
teaches banter = bullying.
"""
import re

F = re.IGNORECASE

SELF_HARM = re.compile(
    r"\b(kys|kill (yo)?ur ?self|kill urself|go (and )?die|neck (yo)?ur ?self|hang (yo)?ur ?self|"
    r"drink bleach|slit (yo)?ur|end (yo)?ur (life|self)|unalive (yo)?ur ?self|"
    r"(nobody|no one|no1) would (miss|care if) (you|u)|world (would be|is) better without (you|u)|"
    r"(you|u) should(n'?t)? (just )?(die|not exist|stop existing)|stop existing|jump off a)\b", F)

THREAT = re.compile(
    r"\b(i('?m| am)? ?(gonna|going to|will|'ll) (kill|hurt|beat|find|stab|shoot|punch|end|destroy|smash) (you|u|ya)|"
    r"(i'?ll|i will|we'?ll|we will) (find|get|beat|hurt|kill) (you|u)|watch (yo)?ur back|"
    r"(you|u)('ll| will| gonna| are gonna) (regret|pay for) |(you|u)'?re (dead|done|finished)\b|"
    r"i know where (you|u) live|wait (till|until) (tomorrow|school|i see you)|see (you|u) after school|"
    r"(i'?ll|i will) (leak|post|share|expose) (your|ur)|(you|u) better (watch|be careful|sleep with one eye)|"
    r"(gonna|going to) (shoot|stab|bomb))", F)

# Sexual = sexual requests, acts, sexualised body talk, sextortion. Misogynist slurs
# used as insults ("slut", "whore", "hoe") are NOT sexual harassment on their own:
# they go to insult (+ identity_hate when aimed at women/girls as a group).
SEXUAL = re.compile(
    r"\b(send (me )?(nudes|pics|a pic|noods|a selfie in bed|something spicy)|nudes|noods|"
    r"(show|flash) (me )?(your|ur) (body|tits|boobs|ass)|horny|"
    r"(suck|lick) (my|ur|your) (dick|cock|balls|tits|pussy)|"
    r"(i'?ll|i will|gonna) (leak|post|share) (your|ur) (pics|nudes|photos)|"
    r"rape (you|u|her|your)|(touch|grab) (your|ur) (body|ass|boobs|tits)|"
    r"what are (you|u) wearing|(you|u) look (so )?(sexy|hot) in (that|bed))\b", F)

SLUR = re.compile(r"\b(slut|whore|thot|hoe|skank|bimbo)s?\b", F)
GENDER_GROUP = re.compile(r"\b(women|girls|females|ladies|feminists?)\b", F)

EXCLUSION = re.compile(
    r"\b((nobody|no one|no1|no body) (likes|wants|loves|invited|cares about|talks to) (you|u)|"
    r"(everyone|every1|we all) (hates?|is laughing at|talks about|ignores?) (you|u)|"
    r"(leave|get out of|kick (you|u)) (the|this|our) (group|chat|team|server)|"
    r"don'?t (invite|add|let) (her|him|them)|made a (new )?(group|chat) without (you|u)|"
    r"(you|u)'?re not (welcome|invited|one of us)|go sit (somewhere|alone)|no friends)\b", F)

IDENTITY = re.compile(
    r"\b(black|white|asian|arabs?|jews?|jewish|muslims?|islam|christians?|hindus?|indian|mexicans?|"
    r"immigrants?|refugees?|gays?|lesbians?|trans(gender)?|queer|fag+(ot)?s?|dyke|retard(ed)?s?|"
    r"autis(tic|m)|disabled|n[i1]gg(a|er)s?|women|girls are|men are|chinks?|spics?|kikes?|tranny)\b", F)

TARGET = re.compile(r"\b(you|u|ur|your|you'?re|yourself|urself|ya|yo|he|she|her|him|they|them|you guys|you all|"
                    r"this guy|this girl|fuckers?)\b", F)
INSULT = re.compile(
    r"\b(stupid|idiot|dumb|ugly|fat|loser|moron|pathetic|worthless|disgusting|trash|retard|"
    r"freak|weirdo|clown|bitch|asshole|dickhead|cunt|bastard|pig|cow|whale|skank|piece of shit|"
    r"asswipe|fag|wanker|twat|prick|scum|jerk|weasel|worm|nerd|f+u+c*k+ ?head|shit ?head|shit ?stain|"
    r"suck(s)?|sucks ass|get a life|"
    r"shut (the (hell|fuck) )?up|stfu|nobody asked|cringe|burn in hell|go to hell|rot in hell|"
    r"fuck (off|you|u|yourself|urself))(s|es)?\b", F)
PROFANITY_ONLY = re.compile(r"\b(fuck|fucking|shit|damn|hell|crap|wtf|omfg|lmao|lol)\b", F)


def relabel(text: str, source_cat: str) -> list:
    """source_cat: the category the crude source mapping gave ('insult', 'identity_hate', 'threat', ...)."""
    t = str(text)
    cats = []
    if SELF_HARM.search(t):
        cats.append("self_harm")
    if THREAT.search(t):
        cats.append("threat")
    if SEXUAL.search(t):
        cats.append("sexual")
    if EXCLUSION.search(t):
        cats.append("exclusion")
    if SLUR.search(t) and source_cat != "safe":
        cats.append("insult")
        if GENDER_GROUP.search(t):
            cats.append("identity_hate")
    if source_cat != "safe" and IDENTITY.search(t) and (source_cat == "identity_hate" or INSULT.search(t)):
        cats.append("identity_hate")
    elif source_cat == "identity_hate" and not cats:
        # annotators marked it as hate against a group; slurs and euphemisms
        # ("lezzas", "koshies") aren't in any word list, so trust the label
        cats.append("identity_hate")
    if source_cat in ("insult", "threat") and not cats:
        if INSULT.search(t) or TARGET.search(t):
            cats.append("insult" if source_cat == "insult" else "threat")
        elif PROFANITY_ONLY.search(t) and len(t) < 120:
            return []          # short untargeted swearing ("fuck yeah", "shit happens"): drop
        else:
            cats.append(source_cat)
    if INSULT.search(t) and TARGET.search(t) and "insult" not in cats and source_cat != "safe":
        cats.append("insult")
    return sorted(set(cats))


if __name__ == "__main__":
    import sys
    from collections import Counter
    import pandas as pd

    root = sys.argv[1] if len(sys.argv) > 1 else "config"
    att = pd.read_csv(f"{root}/attack_parsed_dataset.csv", usecols=["Text", "oh_label"])
    dyn = pd.read_csv(f"{root}/2020-12-31-DynamicallyGeneratedHateDataset-entries-v0.1.csv")
    cbt = pd.read_csv(f"{root}/cyberbullying_dataset.csv")
    rows = ([(t, "insult", "attack") for t in att[att.oh_label == 1].Text] +
            [(t, "identity_hate", "dyn_hate") for t in dyn[dyn.label == "hate"].text] +
            [(t, {"threats": "threat", "hate_speech": "identity_hate", "harassment": "insult"}[l], "cb_types")
             for t, l in zip(cbt.text, cbt.label) if l != "neutral"])
    moved, dropped, examples = Counter(), 0, {}
    for t, c, src in rows:
        new = relabel(t, c)
        if not new:
            dropped += 1
            examples.setdefault("DROPPED", []).append(t)
            continue
        for n in new:
            if n != c:
                moved[(src, c, n)] += 1
                examples.setdefault(n, []).append(t)
    print("public positives checked:", len(rows), "| dropped (untargeted swearing):", dropped)
    for (src, c, n), k in sorted(moved.items(), key=lambda x: -x[1]):
        print(f"  {src:9s} {c:14s} -> +{n:14s} {k}")
    for k, v in examples.items():
        print(f"\n== {k} (examples)")
        for t in v[:10]:
            print("  -", str(t).replace("\n", " ")[:110])
