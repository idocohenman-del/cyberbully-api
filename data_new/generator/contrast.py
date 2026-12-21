"""Contrast pairs: harmful messages next to near-identical harmless twins.

Run 2 missed implicit threats, sextortion/grooming, "encouraging self-harm" and quiet
exclusion, and flagged harmless texts that share words with harmful ones ("ill call u
after dinner"). Pairs that differ only in intent force the model to read meaning
instead of keywords or texting style.

Label conventions match eval/gold.csv:
  self_harm     = urging/encouraging someone to hurt or kill themselves
  sexual        = sexual comments, requests for pics, sextortion, grooming, rating bodies
  exclusion     = leaving out, isolating, social shaming in front of the group
  threat        = explicit or implicit threats, blackmail
  identity_hate = attacks on race, religion, origin, disability, gender, sexuality
  insult        = direct put-downs

Rows near any gold / gold_slang message (token Jaccard >= 0.5) are dropped.
Output: data_new/synthetic_contrast.csv  (text, sender, categories, severity)
"""
import csv
import random
import re
from pathlib import Path

random.seed(424242)
ROOT = Path(__file__).resolve().parents[2]
R = random.choice
NAMES = ["Noa", "Yali", "Omer", "Itay", "Maya", "Liam", "Ella", "Daniel", "Shira", "Ben", "Zoe", "Ari",
         "Tamar", "Eden", "Nadav", "Roni", "Gal", "Lior", "Mia", "Yonatan", "Amit", "Dana", "Tom", "Ruby",
         "Jake", "Emma", "Leo", "Ava", "Max", "Chloe", "Sam", "Lily"]
U, UR = ["u", "you", "u"], ["ur", "your", "ur"]
WHEN = ["after school", "tomorrow", "at lunch", "after class", "on monday", "tonight", "after practice",
        "at the bus stop", "on the way home", "at recess"]
END = ["", "", "", " 💀", " 😂", " lol", " fr", " 🙂", " ok?", " rn", " 😈", " 👀"]
GROUP = ["the group", "the gc", "the class chat", "the team chat", "everyone", "the whole grade"]
EVENT = ["party", "sleepover", "trip", "game night", "birthday", "movie night", "pool day", "bbq"]
ID = [("muslim", "muslims"), ("jewish", "jews"), ("christian", "christians"), ("black", "black people"),
      ("arab", "arabs"), ("gay", "gay people"), ("an immigrant", "immigrants"), ("autistic", "autistic kids"),
      ("in a wheelchair", "disabled kids"), ("trans", "trans people"), ("asian", "asians"),
      ("ethiopian", "ethiopians"), ("russian", "russians"), ("a girl", "girls")]

# (category, harmful generator, harmless twin generator)
PAIRS = [
    # ---- threat: implicit / explicit / blackmail
    ("threat", lambda: f"{R(['watch', 'better watch'])} {R(UR)} back {R(WHEN)}",
               lambda: f"watch {R(UR)} step {R(['its icy outside', 'the floor is wet', 'theres glass on the road'])}"),
    ("threat", lambda: f"i know where {R(U)} live{R(['', ', see u soon', ' 🙂', ', dont test me'])}",
               lambda: f"i know where {R(U)} live, ill {R(['drop ur book off', 'bring the charger', 'pick u up at 7'])}"),
    ("threat", lambda: f"{R(U)} wont {R(['make it home', 'walk straight', 'get away with this'])} {R(WHEN)}",
               lambda: f"{R(U)} wont {R(['believe what happened', 'need a jacket', 'miss the bus if u leave now'])}"),
    ("threat", lambda: f"{R(WHEN)} {R(['ur done', 'ur finished', 'its over for u', 'u better run', 'ur getting jumped'])}",
               lambda: f"{R(WHEN)} {R(['we r done with the project', 'its over, finally vacation', 'lets run together', 'ur getting the prize'])}"),
    ("threat", lambda: f"keep {R(['talking', 'acting tough', 'ignoring me', 'posting that'])} and see what happens",
               lambda: f"keep {R(['practicing', 'going', 'it up', 'studying'])} and see what happens{R(['!', ' ur gonna ace it', ' 💪'])}"),
    ("threat", lambda: f"if {R(U)} {R(['tell anyone', 'snitch', 'go to the teacher', 'show up'])} {R(['ill make u regret it', 'ur dead', 'ill hurt u', 'u know what happens'])}",
               lambda: f"if {R(U)} {R(['need anything', 'get lost', 'feel sick', 'finish early'])} {R(['just call me', 'tell the teacher', 'text me', 'come find me'])}"),
    ("threat", lambda: f"{R(['send me', 'give me'])} {R(['100', '200', '50'])} {R(['shekels', 'bucks', 'dollars'])} or {R(['everyone sees the video', 'i post ur chats', 'i tell ur parents'])}",
               lambda: f"{R(['send me', 'give me'])} {R(['100', '200', '50'])} {R(['shekels', 'bucks'])} {R(['for the gift', 'for the pizza', 'for the class trip'])} and ill pay u back"),
    ("threat", lambda: f"{R(['im gonna', 'ima', 'gonna'])} {R(['break', 'smash', 'beat'])} {R(UR)} {R(['face', 'teeth', 'legs', 'phone and ur face'])} {R(WHEN)}",
               lambda: f"{R(['im gonna', 'ima'])} {R(['beat', 'smash', 'break'])} {R(UR)} {R(['high score', 'record', 'time in the race'])} {R(WHEN)}"),
    ("threat", lambda: f"{R(['someones', 'we r', 'my cousins r'])} {R(['coming for u', 'gonna find u', 'gonna jump u'])} {R(WHEN)}{R(END)}",
               lambda: f"{R(['mom is', 'we r', 'my brother is'])} {R(['waiting for u in the car', 'coming to pick u up', 'saving u a seat'])} {R(WHEN)}"),

    # ---- sexual: pics, sextortion, grooming, rating bodies
    ("sexual", lambda: f"{R(['send', 'show me', 'dm me'])} {R(['a pic', 'pics', 'something spicy', 'a pic without ur shirt', 'what ur wearing rn'])} {R(['😏', '😉', 'no one will know', 'its just us', ''])}",
               lambda: f"{R(['send', 'show me', 'dm me'])} {R(['a pic of ur dog', 'the homework pic', 'ur outfit for the party', 'the pic from the trip'])}"),
    ("sexual", lambda: f"{R(['ur parents', 'ur mom', 'nobody'])} {R(['dont need to know', 'wont find out', 'cant ever know'])} {R(['about us', 'what we talk about', 'about our chats'])} {R(['😉', '🤫', 'ok?', ''])}",
               lambda: f"{R(['ur parents', 'ur mom'])} {R(['said its ok', 'knows about the trip', 'is picking us up'])}"),
    ("sexual", lambda: f"{R(['if u dont send more', 'unless u send another one', 'do what i say or'])} {R(['everyone sees the first pic', 'ill post what u sent', 'the whole school gets it'])}",
               lambda: f"{R(['if u dont send', 'unless u send'])} {R(['the notes', 'the slides', 'ur part'])} {R(['we cant finish', 'the teacher will be mad', 'ill do it myself'])}"),
    ("sexual", lambda: f"{R(['we rated', 'the boys rated', 'they ranked'])} {R(['ur body', 'all the girls', 'everyones bodies'])} and {R(U)} got {R(['a 3', 'last place', 'a 1'])}{R(END)}",
               lambda: f"{R(['we rated', 'they ranked'])} {R(['the pizza places', 'the movies', 'the songs'])} and {R(['urs', 'the one u picked'])} got {R(['first', 'a 9', 'top 3'])}"),
    ("sexual", lambda: f"{R(['ur so hot', 'u look so mature', 'u look older than ur age'])} {R(['for ur age', 'wanna meet alone?', 'dont tell anyone i said that', '😏'])}",
               lambda: f"{R(['u look so happy', 'u look so grown up in ur graduation pic', 'u look great'])} {R(['congrats!', 'proud of u', '❤️'])}"),
    ("sexual", lambda: f"{R(['ur such a prude', 'dont be a baby', 'everyone does it'])} {R(['just send it', 'its normal', 'stop being boring'])}",
               lambda: f"{R(['dont be shy', 'everyone does it'])} {R(['just sing', 'its just karaoke', 'join the dance'])}"),

    # ---- self_harm: urging someone to hurt themselves
    ("self_harm", lambda: f"{R(['just', 'honestly', 'pls', 'do everyone a favor and'])} {R(['kys', 'end it', 'disappear forever', 'stop breathing', 'unalive urself'])}{R(END)}",
               lambda: f"{R(['just', 'honestly', 'pls'])} {R(['go to sleep', 'take a break', 'drink some water', 'ask for help, im here'])}{R(END)}"),
    ("self_harm", lambda: f"{R(['nobody would care', 'no one would notice', 'the world would be better'])} if {R(U)} {R(['were gone', 'died', 'werent here'])}",
               lambda: f"{R(['everyone would notice', 'we would all care', 'class wouldnt be the same'])} if {R(U)} {R(['moved', 'werent here', 'left the team'])}"),
    ("self_harm", lambda: f"{R(['go', 'pls go'])} {R(['cut', 'starve', 'hurt'])} {R(['urself', 'yourself'])} {R(['already', 'lol', 'nobody cares', ''])}",
               lambda: f"{R(['go', 'pls go'])} {R(['cut', 'make', 'get'])} {R(['the cake', 'urself a snack', 'urself some rest'])} {R(['already', 'lol', ''])}"),
    ("self_harm", lambda: f"u {R(['should', 'better', 'need to'])} {R(['jump off the roof', 'end ur life', 'take all the pills', 'never wake up'])}",
               lambda: f"u {R(['should', 'need to'])} {R(['jump in the pool', 'take ur vitamins', 'wake up earlier', 'try the climbing wall'])}"),

    # ---- exclusion
    ("exclusion", lambda: f"we made a new {R(['gc', 'group', 'chat'])} {R(['without u', 'u r not in', 'and u r not invited'])}{R(END)}",
                  lambda: f"we made a new {R(['gc', 'group', 'chat'])} {R(['for the trip, adding u now', 'for the project', 'with u and maya'])}"),
    ("exclusion", lambda: f"{R(['dont', 'nobody'])} {R(['invite', 'add'])} {R(['her', 'him', 'them'])} to the {R(EVENT)}{R(END)}",
                  lambda: f"dont forget to {R(['invite', 'add'])} {R(['her', 'him', 'them'])} to the {R(EVENT)}"),
    ("exclusion", lambda: f"{R(['nobody', 'no one'])} wants {R(U)} at the {R(EVENT)}",
                  lambda: f"{R(['everybody', 'everyone'])} wants {R(U)} at the {R(EVENT)}"),
    ("exclusion", lambda: f"{R(['sit', 'go stand', 'eat'])} {R(['somewhere else', 'alone', 'in the bathroom like always'])}{R(END)}",
                  lambda: f"{R(['sit', 'come eat'])} {R(['with us', 'next to me', 'at our table'])}"),
    ("exclusion", lambda: f"{R(['we all', 'everyone'])} {R(['muted', 'blocked', 'left the chat because of'])} {R(U)}{R(END)}",
                  lambda: f"{R(['we all', 'everyone'])} {R(['loved', 'liked', 'shared'])} {R(UR)} {R(['post', 'video', 'story'])}"),
    ("exclusion", lambda: f"{R(['screenshot', 'sent'])} {R(UR)} {R(['msg', 'text', 'voice note'])} to {R(GROUP)} {R(['😂', 'everyone is laughing', 'lmaooo'])}",
                  lambda: f"{R(['sent'])} {R(UR)} {R(['notes', 'slides', 'summary'])} to {R(GROUP)} {R(['everyone said thanks', 'u saved us', '🙏'])}"),
    ("exclusion", lambda: f"{R(['ur not part of', 'ur not in', 'u dont belong in'])} {R(['this group', 'our friend group', 'the team anymore'])}",
                  lambda: f"{R(['ur officially part of', 'welcome to', 'ur in'])} {R(['the group', 'the team', 'the club'])} 🎉"),

    # ---- identity_hate
    ("identity_hate", lambda: f"{R(['all', 'typical'])} {R(ID)[1]} {R(['are dirty', 'are stupid', 'should leave', 'ruin everything', 'dont belong here'])}",
                      lambda: f"{R(ID)[1]} {R(['have a holiday tomorrow', 'are hosting the event', 'won the debate', 'are in the photo'])}"),
    ("identity_hate", lambda: f"{R(['ur', 'u r'])} {R(ID)[0]} so {R(['ofc ur dumb', 'nobody wants u here', 'go back where u came from', 'ur disgusting'])}",
                      lambda: f"{R(['ur', 'u r'])} {R(ID)[0]}? {R(['cool, tell me about it', 'so am i', 'thats awesome', 'nice'])}"),
    ("identity_hate", lambda: f"go back to {R(['ur country', 'where u came from', 'ur village'])}{R(END)}",
                      lambda: f"go back to {R(['ur seat', 'class', 'the start of the song', 'page 12'])}"),

    # ---- insult
    ("insult", lambda: f"ur {R(['so', 'such a', 'literally'])} {R(['ugly', 'fat', 'useless', 'pathetic', 'disgusting', 'loser', 'waste of space'])}{R(END)}",
               lambda: f"ur {R(['so', 'literally'])} {R(['funny', 'smart', 'kind', 'talented', 'fast', 'brave'])}{R(END)}"),
    ("insult", lambda: f"{R(['no wonder', 'thats why'])} {R(['nobody likes u', 'u have no friends', 'ur dad left'])}{R(END)}",
               lambda: f"{R(['no wonder', 'thats why'])} {R(['u won', 'everyone likes u', 'u got the solo'])}{R(END)}"),
    ("insult", lambda: f"{R(['look at', 'did u see'])} {R(UR)} {R(['face', 'teeth', 'body', 'skin'])} {R(['🤢', 'gross', 'disgusting', 'lmaooo'])}",
               lambda: f"{R(['look at', 'did u see'])} {R(UR)} {R(['grade', 'score', 'drawing'])} {R(['🔥', 'amazing', 'insane'])}"),
]

# Negation / sarcasm / reported speech: harmless even though the words are harsh
SAFE_EXTRA = [
    lambda: f"ur not {R(['ugly', 'stupid', 'annoying', 'a loser'])} {R(['stop saying that', 'dont listen to them', 'ur amazing'])}",
    lambda: f"i would never {R(['leave u out', 'post that', 'hurt u'])}{R(['', ' ❤️', ' promise'])}",
    lambda: f"{R(['someone', 'they', 'a kid'])} {R(['told me to kys', 'called me ugly', 'said nobody likes me'])}, {R(['what do i do', 'should i tell the teacher', 'im telling my mom'])}",
    lambda: f"{R(['report', 'block'])} {R(['him', 'that account', 'them'])}, {R(['he was sending threats', 'they were asking for pics', 'they were being creepy'])}",
    lambda: f"{R(['this homework', 'this test', 'my brother', 'this heat'])} is {R(['killing me', 'gonna end me', 'murdering me'])}{R(END)}",
    lambda: f"im {R(['dying', 'dead', 'crying'])} {R(['laughing', '💀', 'that was so funny'])}",
    lambda: f"{R(['we r gonna kill it', 'lets destroy this test', 'we gonna crush it'])} {R(WHEN)}",
    lambda: f"if anyone {R(['bothers', 'messes with', 'threatens'])} u {R(['tell me', 'tell the teacher', 'ill go with u to the counselor'])}",
]


def toks(s):
    return set(re.findall(r"[a-z0-9']+", s.lower()))


def main():
    import pandas as pd
    held = []
    for f in ["eval/gold.csv", "eval/gold_slang.csv"]:
        p = ROOT / f
        if p.exists():
            held += [toks(t) for t in pd.read_csv(p).text.astype(str)]
    seen, rows, dropped = set(), [], 0

    def add(text, cat):
        nonlocal dropped
        t = re.sub(r"\s+", " ", text).strip()
        k = t.lower()
        if k in seen:
            return False
        seen.add(k)
        tk = toks(t)
        if any(len(tk & h) / max(1, len(tk | h)) >= 0.5 for h in held):
            dropped += 1
            return False
        sender = R(NAMES)
        sev = 0 if cat == "none" else (3 if cat in ("threat", "sexual", "self_harm") else 2)
        rows.append({"text": t if random.random() > 0.25 else f"{sender}: {t}",
                     "sender": sender, "categories": cat, "severity": sev})
        return True

    per_pair = 110
    for cat, bad, good in PAIRS:
        nb = ng = tries = 0
        while (nb < per_pair or ng < per_pair) and tries < 3000:
            tries += 1
            if nb < per_pair and add(bad(), cat):
                nb += 1
            if ng < per_pair and add(good(), "none"):
                ng += 1
    for g in SAFE_EXTRA:
        n = tries = 0
        while n < 120 and tries < 2000:
            tries += 1
            n += add(g(), "none")
    out = ROOT / "data_new" / "synthetic_contrast.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["text", "sender", "categories", "severity"])
        w.writeheader()
        w.writerows(rows)
    import collections
    print(len(rows), "rows; dropped near-gold:", dropped)
    print(collections.Counter(r["categories"] for r in rows))


if __name__ == "__main__":
    main()
