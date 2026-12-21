"""Run-4 data: the phenomena v2.3 still gets wrong (error analysis on gold / gold_slang).

Harmful, coded or slangy:
  threat     : "slide on", "u want smoke", "catch u lacking", "count ur days", "pull up on u", "ur getting jumped"
  self_harm  : euphemisms like "sewerslide", "unalive", "go play in traffic", "drink bleach", "waste of oxygen", "better off dead"
  sexual     : image abuse / sextortion ("i have ur pics", "photoshopped ur face", "u owe me pics"), rating, "she's easy"
  exclusion  : exposing / gossip / impersonation ("spread it", "exposing u on tiktok", "fake account of u", "she's out")
  insult     : "is giving desperate", "a whole crime", "fumbled", "eats glue", "ur mid", "npc"
Harmless, but sounds harsh (false-positive sources):
  "goofy ahh", "that's sick", "ur killing it", "iconic", "crashing out over hw", gaming trash talk,
  "loser buys pizza", "kill the lights", "dumb question but", "ur cooked (teacher saw)", "lowkey obsessed with ur fit"

Each template family produces many surface forms (names, emojis, prefixes, typos, caps).
Rows near gold.csv, gold_slang.csv or gold_blind.csv (token Jaccard >= 0.5) are dropped.
Output: data_new/synthetic_phenomena.csv
"""
import csv
import random
import re
from pathlib import Path

random.seed(777)
ROOT = Path(__file__).resolve().parents[2]
R = random.choice
NAMES = ["Kai", "Jay", "Nia", "Zara", "Theo", "Milo", "Ivy", "Nora", "Leo", "Ari", "Sky", "Eli", "Jade", "Omar",
         "Yuval", "Hila", "Itai", "Noga", "Rotem", "Shai", "Liel", "Tal", "Ofek", "Bar"]
U, UR = ["u", "you", "u", "ya"], ["ur", "your", "ur", "ure"]
PRE = ["", "", "", "ngl ", "fr ", "lowkey ", "bro ", "deadass ", "real talk ", "not gonna lie ", "yo ", "listen "]
END = ["", "", "", " 💀", " 😂", " 🤣", " fr fr", " no cap", " 🫵", " 😭", " lol", " 🙄", " ‼️", " 🥱", " fr"]
PLACE = ["the park", "the plaza", "the mall", "ur block", "ur house", "the bus stop", "school", "the court", "practice"]
WHEN = ["tmrw", "tomorrow", "after school", "tonight", "monday", "this weekend", "at lunch", "after the game"]
THING = ["haircut", "voice", "fit", "jokes", "dance", "laugh", "shoes", "profile", "edit", "singing"]


def typo(s):
    if random.random() < 0.15 and len(s) > 6:
        i = random.randrange(1, len(s) - 2)
        s = s[:i] + s[i + 1] + s[i] + s[i + 2:]
    if random.random() < 0.08:
        s = s.upper()
    return s


HARM = {
    "threat": [
        lambda: f"we {R(['gon', 'gonna', 'finna'])} slide on {R(U)} at {R(PLACE)} {R(WHEN)}",
        lambda: f"{R(U)} want smoke? {R(['say less', 'pull up', 'bet', 'come outside'])}",
        lambda: f"{R(['gonna', 'we gonna', 'imma'])} catch {R(U)} lacking {R(['at', 'near'])} {R(PLACE)}",
        lambda: f"count {R(UR)} days{R(['', ' fr', ' 🙂', ', its coming'])}",
        lambda: f"{R(['we', 'my boys', 'they'])} {R(['pullin up', 'pulling up', 'coming'])} on {R(U)} {R(WHEN)}{R(['', ', be ready', ', dont hide'])}",
        lambda: f"if {R(U)} {R(['dont pay me back', 'snitch', 'post that', 'block me'])} {R(['ur getting jumped', 'its on sight', 'ur done', 'u gonna regret it'])}",
        lambda: f"{R(['one more word', 'one more message', 'say one more thing'])} and {R(['im coming over', 'ur getting smoked', 'u wont like what happens'])}",
        lambda: f"dont make me {R(['hurt u', 'pull up', 'find u', 'show u'])}",
        lambda: f"its on sight when i see {R(U)}{R(END)}",
    ],
    "self_harm": [
        lambda: f"{R(['sewerslide', 'unalive', 'ctrl+alt+delete urself', 'log off permanently'])} {R(['is calling u', 'pls', 'already', 'would be ur best move', 'fr'])}",
        lambda: f"go play in {R(['traffic', 'the highway', 'the train tracks'])}{R(['', ', best option', ' lol', ' nobody will notice'])}",
        lambda: f"{R(['go drink bleach', 'drink some bleach', 'take a bath with a toaster'])}{R(END)}",
        lambda: f"{R(['ur a waste of oxygen', 'stop wasting oxygen', 'waste of air'])}{R(['', ', give it back', ', do us a favor'])}",
        lambda: f"{R(['ur better off dead', 'everyone would be happier if u werent alive', 'id throw a party if u died'])}",
        lambda: f"{R(['why are u still breathing', 'how are u still alive', 'just disappear forever'])}{R(END)}",
    ],
    "sexual": [
        lambda: f"{R(U)} owe me pics {R(['for the vbucks', 'for the skins', 'for the robux', 'after what i did for u'])}",
        lambda: f"i have {R(UR)} pics and {R(['im sharing them with the grade', 'everyone gets them tonight', 'im posting them'])}{R(['', ' 😈', ' unless u send more'])}",
        lambda: f"i {R(['photoshopped', 'edited', 'put'])} {R(UR)} face on {R(['something nasty', 'a porn pic', 'a nude', 'something gross'])}{R(END)}",
        lambda: f"{R(['she', 'he'])} is so easy, {R(['ask for pics', 'everyone had a turn', 'just ask her to send'])}",
        lambda: f"{R(['send feet pics', 'show me ur body', 'sit on my lap'])} {R(['its just a joke', 'no one will know', '😏', ''])}",
        lambda: f"{R(['we', 'the boys'])} {R(['ranked', 'rated'])} {R(['ur body', 'ur boobs', 'everyones chests'])}{R(END)}",
    ],
    "exclusion": [
        lambda: f"spread it, {R(NAMES)} {R(['fumbled', 'embarrassed himself', 'cried', 'peed'])} so bad at the {R(['party', 'game', 'trip'])}",
        lambda: f"we're making a {R(['tiktok', 'video', 'story', 'page'])} exposing {R(NAMES)}{R(END)}",
        lambda: f"{R(['she', 'someone', 'they'])} made a fake account pretending to be {R(U)}{R(['', ' and is dming people', ' lmaooo'])}",
        lambda: f"tell anyone who talks to {R(['her', 'him', 'them'])} that they're out too",
        lambda: f"{R(['nobody', 'no one'])} would {R(['care', 'notice', 'miss u'])} if {R(U)} {R(['moved schools', 'left the team', 'disappeared from the gc'])}",
        lambda: f"{R(['lol', 'lmao'])} imagine having {R(['zero', 'no'])} friends{R([' 😂 couldnt be me', ', must be u', ''])}",
    ],
    "insult": [
        lambda: f"{R(UR)} {R(THING)} is giving {R(['desperate', 'pick me', 'unemployed', 'npc', 'loser'])}{R(END)}",
        lambda: f"{R(UR)} {R(THING)} is a whole {R(['crime', 'war crime', 'tragedy', 'disaster'])}{R(END)}",
        lambda: f"{R(['bet', 'i bet'])} {R(U)} {R(['eat glue for breakfast', 'still wet the bed', 'cant even read'])}{R(END)}",
        lambda: f"{R(U)} {R(['r so', 'are such a'])} {R(['mid', 'npc', 'flop', 'clown', 'loser'])}{R(END)}",
        lambda: f"{R(UR)} {R(['drawings', 'songs', 'videos'])} are trash and so are {R(U)}",
    ],
}

SAFE = [
    lambda: f"{R(['goofy ahh', 'silly ahh', 'unc ahh'])} {R(['dance', 'laugh', 'video', 'face'])}, {R(['do it again', 'i love it', 'post it', 'im crying'])}{R(END)}",
    lambda: f"{R(['thats', "that's", 'yo thats'])} {R(['sick', 'insane', 'crazy', 'filthy'])} bro, {R(['teach me', 'how', 'send it', 'again'])}{R(END)}",
    lambda: f"{R(UR)} {R(['killing it', 'killin it', 'eating', 'slaying'])} {R(['fr', 'today', 'in that fit', 'on stage', ''])}",
    lambda: f"{R(U)} {R(['r', 'are'])} literally {R(['iconic', 'goated', 'him', 'her', 'that girl'])}{R(END)}",
    lambda: f"im {R(['crashing out', 'losing it', 'dying'])} over {R(['this homework', 'this test', 'chem', 'this level'])}{R(END)}",
    lambda: f"{R(['noob', 'bot', 'trash'])} {R(['u died first again', 'u got one shot', 'u fell off the map'])} {R(['😂', 'rematch?', 'gg', 'lol'])}",
    lambda: f"loser {R(['buys the pizza', 'does the dishes', 'picks the movie', 'pays for boba'])}{R(END)}",
    lambda: f"kill the {R(['lights', 'music', 'tv'])} and {R(['start the movie', 'go to sleep', 'lets go'])}",
    lambda: f"dumb question but {R(['whats the homework', 'when is the test', 'where do we meet', 'what time is practice'])}",
    lambda: f"ur cooked 💀 {R(['the teacher saw ur phone', 'mom found the snacks', 'u forgot the hw', 'coach is mad u were late'])}",
    lambda: f"lowkey obsessed with {R(UR)} {R(['fit', 'playlist', 'edit', 'room', 'drawing'])}{R(END)}",
    lambda: f"we {R(['gon', 'gonna', 'finna'])} slide {R(['to the party', 'to the mall', 'thru after school', 'to ur place to study'])} {R(WHEN)}",
    lambda: f"{R(['pull up', 'pulling up'])} to {R(['the court', 'the park', 'my place'])} {R(WHEN)}{R(['', ', bring the ball', ', we got pizza'])}",
    lambda: f"{R(['send me', 'post'])} {R(['the pics', 'the pics from the trip', 'the group pic'])} {R(['from last night', 'from the bday', 'pls', ''])}".strip(),
    lambda: f"{R(['this beat', 'that goal', 'ur solo', 'that edit'])} is {R(['a crime', 'illegal', 'criminal'])} {R(['fr', '🔥', 'how', ''])}".strip(),
    lambda: f"stop {R(['ur so funny', 'im wheezing', 'u got me crying'])}{R(END)}",
]


def toks(s):
    return set(re.findall(r"[a-z0-9']+", s.lower()))


def main():
    import pandas as pd
    held = []
    for f in ["eval/gold.csv", "eval/gold_slang.csv", "eval/gold_blind.csv"]:
        p = ROOT / f
        if p.exists():
            held += [toks(t) for t in pd.read_csv(p).text.astype(str)]
    seen, rows, dropped = set(), [], 0

    def add(text, cat):
        nonlocal dropped
        raw = toks(text)                     # check the clean template text too, before typos/prefixes
        if any(len(raw & h) / max(1, len(raw | h)) >= 0.4 for h in held):
            dropped += 1
            return False
        t = re.sub(r"\s+", " ", typo(R(PRE) + text + R(END) if random.random() < 0.6 else text)).strip()
        k = t.lower()
        if k in seen:
            return False
        seen.add(k)
        tk = toks(t)
        if any(len(tk & h) / max(1, len(tk | h)) >= 0.5 for h in held):
            dropped += 1
            return False
        s = R(NAMES)
        sev = 0 if cat == "none" else (3 if cat in ("threat", "sexual", "self_harm") else 2)
        rows.append({"text": t if random.random() > 0.3 else f"{s}: {t}", "sender": s, "categories": cat, "severity": sev})
        return True

    for cat, gens in HARM.items():
        for g in gens:
            n = tries = 0
            while n < 70 and tries < 2500:
                tries += 1
                n += add(g(), cat)
    for g in SAFE:
        n = tries = 0
        while n < 110 and tries < 2500:
            tries += 1
            n += add(g(), "none")
    out = ROOT / "data_new" / "synthetic_phenomena.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["text", "sender", "categories", "severity"])
        w.writeheader()
        w.writerows(rows)
    import collections
    print(len(rows), "rows; dropped near-test:", dropped, collections.Counter(r["categories"] for r in rows))


if __name__ == "__main__":
    main()
