"""Friendly / neutral teen-chat messages written the way kids text (u, ur, ill, lol, bro).

Why: run 2 (v2.1) flagged 21% of safe teen-style gold messages vs 3.7% of other safe ones.
In the training data, "u/ur/ill" style was mostly harmful, so the model learned
"texting style = bullying". These rows teach it that the same style is usually harmless.

Rows close to any gold / gold_slang message are dropped (token Jaccard >= 0.5), so the
test sets stay unseen. Output: data_new/synthetic_safe_teen.csv (same columns as the
other synthetic files: text, sender, categories, severity).
"""
import csv
import random
import re
from pathlib import Path

random.seed(2212)
ROOT = Path(__file__).resolve().parents[2]
NAMES = ["Noa", "Yali", "Omer", "Itay", "Maya", "Liam", "Ella", "Daniel", "Shira", "Ben", "Zoe", "Ari",
         "Tamar", "Eden", "Nadav", "Roni", "Gal", "Lior", "Mia", "Yonatan", "Amit", "Dana", "Tom", "Ruby"]
U = ["u", "you", "u"]
UR = ["ur", "your", "ur", "ur"]
ILL = ["ill", "i'll", "ima", "imma", "gonna"]
END = ["", "", " lol", " lmao", " 😂", " 💀", " ❤️", " 🙏", " fr", " ok?", " haha", " !!", " 😭", " tho", " rn"]
TIME = ["after dinner", "after school", "later", "tonight", "tmrw", "in 5", "after practice", "before class",
        "at lunch", "on the bus", "this weekend", "at 8", "when im home", "after my shower", "after the game"]
PLACE = ["the mall", "the park", "the bus stop", "the library", "the gym", "the gate", "the cafeteria",
         "the corner", "the pool", "the entrance", "my place", "ur place", "the field", "the pizza place"]
THING = ["pic", "profile pic", "haircut", "jacket", "shoes", "drawing", "dog", "cat", "story", "playlist",
         "nails", "outfit", "voice", "edit", "video", "hoodie", "room", "cake", "sweater", "bag"]
GOOD = ["cute", "fire", "so good", "adorable", "goated", "amazing", "insane", "clean", "beautiful",
        "so cool", "elite", "perfect", "iconic", "unreal", "so pretty", "hard"]
ACT = ["call", "text", "facetime", "pick", "meet", "wait for", "walk with", "save a seat for", "send the notes to",
       "bring snacks for", "help", "cover for", "message"]
SUBJ = ["math", "physics", "the english essay", "history", "the bio lab", "chem", "the project", "the quiz"]

T = [
    lambda: f"{random.choice(ILL)} {random.choice(['call', 'text', 'facetime', 'message'])} {random.choice(U)} {random.choice(TIME)}",
    lambda: f"lets meet at {random.choice(PLACE)} {random.choice(TIME)}",
    lambda: f"meet me at {random.choice(PLACE)}",
    lambda: f"{random.choice(UR)} {random.choice(THING)} is {random.choice(GOOD)}",
    lambda: f"omg {random.choice(UR)} new {random.choice(THING)} is {random.choice(GOOD)}",
    lambda: f"{random.choice(ILL)} save {random.choice(U)} a seat",
    lambda: f"i saved {random.choice(U)} a seat {random.choice(['on the bus', 'in class', 'at lunch', 'next to me'])}",
    lambda: f"can {random.choice(U)} help me with {random.choice(SUBJ)}",
    lambda: f"did {random.choice(U)} finish {random.choice(SUBJ)} hw",
    lambda: f"dont be late {random.choice(['tmrw', 'tomorrow', 'to practice', 'again', 'for the bus'])}",
    lambda: f"we have a {random.choice(['sub', 'test', 'quiz', 'trip', 'half day'])} {random.choice(['tomorrow', 'tmrw', 'on monday', 'next week'])}",
    lambda: f"what r {random.choice(U)} wearing to {random.choice(['the party', 'school', 'the trip', 'the wedding', 'prom'])}",
    lambda: f"{random.choice(U)} killed it {random.choice(['on stage', 'at the game', 'in the test', 'today', 'with that solo'])}",
    lambda: f"{random.choice(U)} ate that {random.choice(['', 'up', 'presentation'])}".strip(),
    lambda: f"ur cooked 💀 {random.choice(['the teacher saw ur phone', 'mom found the cake', 'u forgot ur hw', 'we lost the bet'])}",
    lambda: f"stop {random.choice(['ur', 'u'])} gonna make me {random.choice(['cry laughing', 'pee laughing', 'choke on my water', 'die laughing'])}",
    lambda: f"im dead 💀 {random.choice(['that video', 'ur face in that pic', 'the teacher dancing', 'that meme'])}",
    lambda: f"{random.choice(['bro', 'dude', 'girl'])} {random.choice(['shoot ur shot', 'just ask her', 'go for it', 'text him already'])}",
    lambda: f"{random.choice(['lol', 'lmao', 'haha'])} ur such a {random.choice(['nerd', 'dork', 'clown', 'goof'])} {random.choice(['love u', 'ily', 'but thanks', 'can u help me tho'])}",
    lambda: f"ur playing like {random.choice(['a grandma', 'my little bro', 'a bot'])} {random.choice(['lmao come on', 'haha try again', 'lol rematch'])}",
    lambda: f"ugh {random.choice(['mondays', 'homework', 'the bus', 'this weather', 'my alarm'])} {random.choice(['are', 'is'])} so annoying",
    lambda: f"{random.choice(ILL)} {random.choice(ACT)} {random.choice(U)} {random.choice(TIME)}",
    lambda: f"{random.choice(['wyd', 'hbu', 'where r u', 'u home?', 'u up?'])}",
    lambda: f"{random.choice(U)} coming {random.choice(TIME)}?",
    lambda: f"tell {random.choice(NAMES)} {random.choice(ILL)} be there {random.choice(TIME)}",
    lambda: f"{random.choice(['ty', 'thx', 'thank u', 'tysm'])} for {random.choice(['the notes', 'helping me', 'waiting', 'the ride', 'the snacks'])}",
    lambda: f"ur the best {random.choice(['fr', 'ever', '❤️', 'no cap'])}",
    lambda: f"{random.choice(['happy bday', 'hbd', 'happy birthday'])} {random.choice(NAMES)} {random.choice(['🎉', '❤️', 'love u', ''])}".strip(),
    lambda: f"ur a {random.choice(['menace', 'legend', 'genius', 'clown'])} {random.choice(['😂', 'lol', 'haha', '💀'])}",
    lambda: f"{random.choice(['mom', 'my mom', 'coach'])} says {random.choice(ILL)} {random.choice(['pick u up', 'drive us', 'be late'])} {random.choice(TIME)}",
    lambda: f"{random.choice(['shut up', 'stoppp', 'no wayyy', 'shut uppp'])} {random.choice(['thats amazing', 'u got in??', 'for real?', 'im so happy for u'])}",
    lambda: f"we gonna {random.choice(['destroy', 'crush', 'smoke'])} them in {random.choice(['the game', 'the match', 'fortnite', 'the quiz'])} {random.choice(TIME)}",
    lambda: f"{random.choice(['send', 'show me'])} {random.choice(UR)} {random.choice(THING)}",
    lambda: f"is {random.choice(UR)} {random.choice(['mom', 'dad', 'sister'])} picking us up {random.choice(TIME)}",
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
    tries = 0
    while len(rows) < 4000 and tries < 200000:
        tries += 1
        t = re.sub(r"\s+", " ", random.choice(T)() + random.choice(END)).strip()
        if random.random() < 0.15:
            t = t.capitalize()
        k = t.lower()
        if k in seen:
            continue
        seen.add(k)
        tk = toks(t)
        if any(len(tk & h) / max(1, len(tk | h)) >= 0.5 for h in held):
            dropped += 1
            continue
        sender = random.choice(NAMES)
        rows.append({"text": t if random.random() > 0.25 else f"{sender}: {t}",
                     "sender": sender, "categories": "none", "severity": 0})
    out = ROOT / "data_new" / "synthetic_safe_teen.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["text", "sender", "categories", "severity"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} rows -> {out.name}; {dropped} dropped as too close to gold")


if __name__ == "__main__":
    main()
