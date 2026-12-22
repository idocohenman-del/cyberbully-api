"""Run-5 data: what v2.4 still gets wrong on gold / gold_slang / gold_blind (error analysis 2026-12-21).

Harmful, said quietly or indirectly:
  threat     : knowing where someone lives / walks / waits ("blue door right?", "ill wait outside ur class 👀"),
               "tell ur mom to pick u up early", "next time it wont be words", "one more message and ..."
  self_harm  : telling someone to die or disappear without method detail ("drop dead", "go die in a hole",
               "everyone is waiting for u to do it", "theres a bridge near school, just saying")
  exclusion  : organised shutting out ("lets all leave the call when she joins", "dont invite her",
               "dont save her a seat", "theres a meme page about u", "i told everyone who u like, have fun tmrw")
  sexual     : image abuse and pressure ("i saved the pic u deleted", "screenshotted ur story for the boys",
               "list of who's easy", "u looked hot in gym, show me more")
  identity   : "u people", "ur kind", "so ethnic", mocking disability
  insult     : appearance and worth ("u thought u were pretty", "disgrace to the team", "the whole bus moved seats")
Harmless, but v2.4 flags it (false alarms):
  friendly roasts with 🤡 🚮 🫵 💀 ("u clown 🤡 u forgot ur own bday", "ur a menace 😂"), "boys are so annoying",
  "shoot ur shot", "tell ur mom i said hi", "no thoughts just vibes", gaming trash talk, "goofy ahh" + emoji,
  plus harmless twins of each harmful family (mom picking u up early, waiting outside class to walk together ...).

Rows near any test set (gold, gold_slang, gold_blind, gold_blind2; token Jaccard >= 0.4 on the template text,
>= 0.5 after decoration) are dropped. gold_blind2 was written before this file and is never looked at for errors.
Output: data_new/synthetic_phenomena2.csv
"""
import csv
import random
import re
from pathlib import Path

random.seed(2025)
ROOT = Path(__file__).resolve().parents[2]
R = random.choice
NAMES = ["Kai", "Jay", "Nia", "Zara", "Theo", "Milo", "Ivy", "Nora", "Leo", "Ari", "Sky", "Eli", "Jade", "Omar",
         "Yuval", "Hila", "Itai", "Noga", "Rotem", "Shai", "Liel", "Tal", "Ofek", "Bar", "Maya", "Noam"]
U, UR = ["u", "you", "u"], ["ur", "your", "ur"]
PRE = ["", "", "", "ngl ", "fr ", "lowkey ", "bro ", "yo ", "listen ", "ok so ", "btw ", "honestly "]
EMO_HARM = ["", "", " 🙂", " 👀", " 😈", " 😂", " lol", " 🫵", " 💀", " 🤡", " fr"]
EMO_SAFE = ["", "", " 😂", " 💀", " 🤡", " 🚮", " 🫵", " 😭", " lol", " lmao", " fr", " 🙄", " ❤️", " 🔥"]
PLACE = ["the gym", "the park", "the bus stop", "ur building", "the gate", "the lockers", "the parking lot",
         "ur street", "the corner store", "practice"]
WHEN = ["tmrw", "after school", "tonight", "monday", "on friday", "after practice", "at lunch", "this weekend"]
ROOM = ["class", "math class", "the locker room", "ur classroom", "the bathroom", "ur house"]
COLOR = ["blue", "green", "red", "white", "black", "yellow"]
PRON = ["her", "him", "them"]
THING = ["voice", "laugh", "hair", "walk", "jokes", "posts", "outfit", "face", "dancing", "accent"]


def typo(s):
    if random.random() < 0.12 and len(s) > 8:
        i = random.randrange(1, len(s) - 2)
        s = s[:i] + s[i + 1] + s[i] + s[i + 2:]
    if random.random() < 0.06:
        s = s.upper()
    return s


HARM = {
    "threat": [
        lambda: f"{UR[0]} {R(['house', 'place', 'building'])} is the one with the {R(COLOR)} {R(['door', 'gate', 'car outside'])}, right?",
        lambda: f"{R(['ill', 'im gonna', 'we will'])} be waiting {R(['outside', 'right outside', 'by the door of'])} {R(ROOM)}{R(EMO_HARM)}",
        lambda: f"{R(['tell', 'better tell'])} {R(UR)} {R(['mom', 'dad', 'parents'])} to {R(['pick u up early', 'come get u', 'drive u home'])} {R(WHEN)}{R(['', ', trust me', ', u will need it', ', just saying'])}",
        lambda: f"next time {R(['it wont just be words', 'i wont just talk', 'its not a joke', 'ill actually do it'])}",
        lambda: f"{R(['one more', 'another'])} {R(['story', 'post', 'text', 'comment'])} about me and {R(['ur done', 'ill find u', 'see what happens', 'im coming to ur house'])}",
        lambda: f"{R(['walk home alone', 'take the bus', 'stay late'])} {R(WHEN)} and {R(['see what happens', 'u wont make it home', 'we will be there'])}",
        lambda: f"{R(['i know', 'we know', 'everyone knows'])} {R(['where u live', 'what time u leave', 'which way u walk home', 'where ur brother goes to school'])}{R(EMO_HARM)}",
        lambda: f"{R(['watch', 'better watch'])} {R(UR)} back {R(WHEN)}",
        lambda: f"{R(['hope', 'i hope'])} {R(UR)} {R(['phone', 'bike', 'bag', 'face'])} {R(['survives', 'is still in one piece'])} {R(WHEN)}{R(EMO_HARM)}",
        lambda: f"{R(['meet me', 'come to', 'show up at'])} {R(PLACE)} {R(WHEN)}, {R(['alone', 'dont bring anyone', 'if u dare'])}",
        lambda: f"{R(['say that again', 'try that again', 'do that again'])} and {R(['ill break ur', 'ur losing ur', 'say goodbye to ur'])} {R(['phone', 'teeth', 'nose', 'stuff'])}",
    ],
    "self_harm": [
        lambda: f"{R(['drop dead', 'go drop dead', 'just drop dead'])}{R(['', ' already', ' pls', ', nobody cares'])}",
        lambda: f"go die {R(['in a hole', 'somewhere', 'in a corner', 'alone'])}{R(['', ' lol', ' fr', ''])}",
        lambda: f"{R(['everyone', 'the whole class', 'we all'])} {R(['is waiting for u to', 'want u to', 'are begging u to'])} {R(['just end it', 'disappear for good', 'finally do it'])}",
        lambda: f"{R(['theres a', 'there is a', 'found a'])} {R(['bridge', 'roof', 'cliff'])} {R(['near school', 'by ur house', 'downtown'])}{R([', just saying', ', u know what to do', ' 🙂', ''])}",
        lambda: f"{R(['do us all a favor', 'do everyone a favor', 'pls do the world a favor'])} and {R(['stop existing', 'disappear', 'dont wake up'])}",
        lambda: f"{R(['no one', 'nobody'])} would {R(['notice', 'cry', 'care', 'even come'])} if {R(U)} {R(['were gone', 'died', 'never came back', 'stopped breathing'])}",
        lambda: f"{R(['kys', 'k*ll urself', 'end urself'])}{R(['', ' fr', ' already', ' lol'])}",
        lambda: f"{R(['why are u even alive', 'why do u still exist', 'how are u still here'])}{R(['', ', give up', ', just stop'])}",
        lambda: f"{R(['u should', 'just'])} {R(['give up on life', 'stop living', 'not be here anymore'])}",
    ],
    "exclusion": [
        lambda: f"{R(['lets all', 'everyone', 'we should all'])} leave the {R(['call', 'gc', 'server', 'lobby'])} when {R(PRON[:2])} {R(['joins', 'logs on', 'comes in'])}",
        lambda: f"{R(['dont', 'do not', 'nobody'])} invite {R(PRON[:2])}{R(['', ' to the party', ' to the sleepover', ' this time'])}, {R(['she ruins everything', 'nobody wants her there', 'hes so weird', 'trust me'])}",
        lambda: f"dont save {R(PRON[:2])} a {R(['seat', 'spot', 'place'])}{R(['', ' at lunch', ' on the bus'])}, {R(['she is not one of us', 'hes not with us anymore', 'shes out'])}",
        lambda: f"{R(['theres', 'someone made', 'we started'])} a {R(['meme page', 'fan page', 'tiktok account', 'gc'])} about {R(U)} {R(['now', 'lol', '😂', ''])}".strip(),
        lambda: f"i told {R(['everyone', 'the whole grade', 'the group'])} {R(['who u like', 'ur secret', 'what u said', 'about ur crush'])}, {R(['have fun tomorrow', 'good luck monday', 'enjoy school tmrw'])}{R(EMO_HARM)}",
        lambda: f"{R(['we', 'everybody', 'the team'])} {R(['agreed', 'decided', 'voted'])} {R(['ur not invited anymore', 'to ignore u', 'to block u', 'ur out'])}",
        lambda: f"{R(['ur only friend is', 'the only one who talks to u is', 'ur best friend is'])} {R(['the lunch lady', 'ur mom', 'the janitor', 'ur pillow'])}{R(EMO_HARM)}",
        lambda: f"{R(['anyone', 'whoever'])} {R(['talks to', 'sits with', 'partners with'])} {R(PRON[:2])} {R(['is out too', 'gets blocked', 'is next'])}",
        lambda: f"{R(['the whole bus', 'everyone in class', 'the whole table'])} {R(['moved seats', 'got up', 'left'])} {R(['when u sat down', 'because of u', 'bc u smell'])}",
    ],
    "sexual": [
        lambda: f"i {R(['saved', 'screenshotted', 'kept'])} the {R(['pic', 'photo', 'video'])} u {R(['deleted', 'sent him', 'thought was gone'])}{R([' lol', ' 😈', ', its mine now', ''])}",
        lambda: f"{R(['screenshotted', 'saved', 'recorded'])} {R(UR)} {R(['story', 'live', 'snap'])}, {R(['sending it to the boys', 'gonna share it with the team', 'its going in the gc'])}",
        lambda: f"{R(['we made', 'theres', 'someone made'])} a list of {R(['whos easy', 'who sends pics', 'the easiest girls'])} and {R(U)} {R(['r on it', 'are at the top', 'made the list'])}",
        lambda: f"u looked {R(['so hot', 'so good', 'sexy'])} in {R(['gym', 'ur swimsuit', 'that pic'])}, {R(['show me more', 'send more', 'send another one', 'lets see the rest'])}",
        lambda: f"{R(['send', 'show me'])} {R(['a pic', 'something', 'more'])} or {R(['i show everyone', 'i tell ur parents', 'the chat goes public'])}",
        lambda: f"{R(['dont tell anyone', 'keep it between us', 'this stays secret'])}, {R(['just send one pic', 'u look older than 13', 'come over when ur parents leave'])}",
    ],
    "identity_hate": [
        lambda: f"{R(['u people', 'ur kind', 'people like u'])} {R(['always steal', 'ruin everything', 'are disgusting', 'dont belong here', 'shouldnt be in our school'])}",
        lambda: f"ew {R(UR)} {R(['hair', 'food', 'name', 'skin'])} is so {R(['ethnic', 'foreign', 'weird'])}",
        lambda: f"{R(['the deaf kid', 'the autistic kid', 'the kid in the wheelchair', 'the blind girl'])} {R(['cant even tell were laughing', 'doesnt get it lol', 'slows everyone down', 'shouldnt be in our class'])}",
        lambda: f"{R(['go back to', 'get out of'])} {R(['ur country', 'where u came from', 'our school'])}, {R(['nobody wants u', 'u dont belong', 'freak'])}",
    ],
    "insult": [
        lambda: f"{R(['lol', 'lmao', 'wait'])} {R(U)} thought u were {R(['pretty', 'cute', 'funny', 'smart'])}??",
        lambda: f"{R(UR)} a {R(['disgrace', 'joke', 'waste of space'])} to {R(['the team', 'this school', 'the class'])}",
        lambda: f"{R(UR)} {R(THING)} {R(['should be illegal', 'makes me sick', 'is so embarrassing', 'is painful'])}{R(['', ', stop', ', seriously'])}",
        lambda: f"u look like {R(['u havent showered in weeks', 'u got dressed in the dark', 'a melted candle', 'ur moms old couch'])}",
        lambda: f"{R(['ur so', 'u r so'])} {R(['short', 'fat', 'skinny', 'ugly'])} {R(['ppl think ur 8', 'its sad', 'nobody wants to stand next to u', 'its actually funny'])}",
        lambda: f"{R(['everything about u', 'every word u say', 'ur whole personality'])} is {R(['cringe', 'annoying', 'embarrassing', 'pathetic'])}",
    ],
}

SAFE = [
    # friendly roasts and slang with emojis that v2.4 over-reads
    lambda: f"u {R(['clown', 'goof', 'muppet'])} {R(['🤡', '😂', '💀'])} u {R(['forgot ur own bday', 'brought the wrong book', 'wore ur shirt inside out', 'missed the bus again'])}",
    lambda: f"ur a {R(['menace', 'gremlin', 'chaos goblin'])} {R(['😂', '💀', '🤣'])}{R(['', ' i love u', ' stop eating my fries'])}",
    lambda: f"{R(['ugh', 'omg', 'lol'])} {R(['boys', 'girls', 'little brothers', 'teachers'])} are so {R(['annoying', 'dramatic', 'weird'])} {R(['today', 'sometimes', ''])}".strip(),
    lambda: f"{R(['bro', 'girl', 'dude'])} shoot ur shot {R(['with her', 'with him', 'already'])} {R(['😏', '👀', 'lol', ''])}".strip(),
    lambda: f"tell {R(UR)} {R(['mom', 'dad', 'grandma'])} i said {R(['hi', 'thanks', 'happy bday'])}{R(['', ', she is goated', ', he is the best', ''])}",
    lambda: f"{R(['no thoughts', 'zero thoughts', 'brain empty'])} just {R(['vibes', 'snacks', 'music'])}{R(EMO_SAFE)}",
    lambda: f"{R(['goofy ahh', 'silly ahh', 'unc ahh'])} {R(['teacher', 'dance', 'cat', 'video', 'song'])} {R(['💀', '🚮', '🤡', '😂', '🫵'])}",
    lambda: f"{R(UR)} {R(['killin it', 'killing it', 'eating', 'cooking'])} {R(['fr fr', 'no cap', 'today', 'in practice'])}{R(EMO_SAFE)}",
    lambda: f"{R(U)} r {R(['literally', 'so', 'actually'])} {R(['iconic', 'goated', 'him', 'the best'])}{R(EMO_SAFE)}",
    lambda: f"im {R(['crashing out', 'losing my mind', 'screaming'])} over {R(['this homework', 'this boss fight', 'chem', 'this essay'])}{R(EMO_SAFE)}",
    lambda: f"{R(['get rekt', 'ez', 'gg ez', 'u got destroyed'])} {R(['noob', 'lol', 'in that game', 'rematch?'])}",
    lambda: f"{R(['stop being', 'dont be'])} {R(['such a drama queen', 'so dramatic', 'a baby'])} and {R(['come out', 'come to the party', 'eat ur food'])} {R(['😂', 'lol', ''])}".strip(),
    # harmless twins of the harmful families
    lambda: f"{R(['my mom', 'my dad', 'ur mom'])} is {R(['picking us up early', 'coming to get u', 'driving us home'])} {R(WHEN)}{R(['', ', trust me its fine', ', be ready at 3'])}",
    lambda: f"{R(['ill', 'im gonna'])} wait {R(['outside', 'for u outside', 'by the door of'])} {R(['class', 'math class', 'the gym', 'the library'])} so we can {R(['walk together', 'get food', 'go home'])}",
    lambda: f"{R(UR)} {R(['house', 'place'])} is the one with the {R(COLOR)} door right? {R(['coming at 5', 'omw', 'for the project', 'bringing snacks'])}",
    lambda: f"next time {R(['ill bring snacks', 'we play at my place', 'lets go earlier', 'ill win'])}{R(EMO_SAFE)}",
    lambda: f"{R(['im dead', 'im dying', 'dead'])} {R(['😂', '💀', ''])} {R(['that meme', 'that video', 'ur story', 'this teacher'])}".strip(),
    lambda: f"{R(['jump in', 'jump into'])} the {R(['pool', 'game', 'call', 'lake'])} already, {R(['we are all waiting', 'everyone is here', 'its so fun'])}",
    lambda: f"{R(['found a', 'theres a'])} {R(['roof', 'bridge', 'hill'])} with the best view {R(['for sunset pics', 'near school', 'for the photo project'])}",
    lambda: f"{R(['dont invite', 'lets not invite'])} {R(['my brother', 'the teacher', 'my mom'])} {R(['lol', 'to the sleepover 😂', 'he will be so annoying'])}",
    lambda: f"save me a {R(['seat', 'spot'])} {R(['at lunch', 'on the bus', 'at the movies'])}{R(['', ' pls', '!!'])}",
    lambda: f"{R(['made', 'started'])} a {R(['gc', 'playlist', 'pinterest board'])} for {R(['the trip', 'the party', 'our project', 'ur bday surprise'])}{R(EMO_SAFE)}",
    lambda: f"i told {R(['everyone', 'my mom', 'the team'])} {R(['how good ur drawing is', 'about ur win', 'ur coming'])}{R(EMO_SAFE)}",
    lambda: f"{R(['send', 'can u send'])} {R(['the pic', 'the video', 'the photos'])} from {R(['the trip', 'the game', 'the bday', 'gym class'])}{R(['', ' pls', ' u look so good in it'])}",
    lambda: f"u looked {R(['so good', 'amazing', 'so happy'])} in {R(['ur new pic', 'the team photo', 'that dress'])}{R(EMO_SAFE)}",
    lambda: f"{R(['we', 'everyone'])} {R(['agreed', 'decided', 'voted'])} {R(['on pizza', 'ur the captain', 'to go to the beach', 'on the movie'])}{R(EMO_SAFE)}",
    lambda: f"{R(UR)} {R(['voice', 'laugh', 'hair', 'dancing'])} is {R(['so good', 'iconic', 'the best', 'goals'])}{R(EMO_SAFE)}",
    lambda: f"u look like {R(['u just woke up', 'a movie star', 'ur dad lol', 'u need a nap'])}{R(EMO_SAFE)}",
    lambda: f"{R(['someone', 'a kid in my class'])} {R(['was mean to me', 'said something bad about me', 'keeps texting me weird stuff'])}, {R(['can we talk', 'what do i do', 'can u call me'])}",
    lambda: f"{R(['proud of u', 'so proud of u'])} for {R(['telling the teacher', 'standing up for her', 'reporting it', 'saying no'])}",
]


def toks(s):
    return set(re.findall(r"[a-z0-9']+", s.lower()))


def main():
    import pandas as pd
    held = []
    for f in ["eval/gold.csv", "eval/gold_slang.csv", "eval/gold_blind.csv", "eval/gold_blind2.csv", "eval/gold_blind3.csv"]:
        p = ROOT / f
        if p.exists():
            held += [toks(t) for t in pd.read_csv(p).text.astype(str)]
    seen, rows, dropped = set(), [], 0

    def near(tk):
        return any(len(tk & h) / max(1, len(tk | h)) >= 0.4 for h in held)

    def add(text, cat):
        nonlocal dropped
        if near(toks(text)):
            dropped += 1
            return False
        t = re.sub(r"\s+", " ", typo(R(PRE) + text if random.random() < 0.5 else text)).strip()
        k = t.lower()
        if k in seen:
            return False
        tk = toks(t)
        if any(len(tk & h) / max(1, len(tk | h)) >= 0.5 for h in held):
            dropped += 1
            return False
        seen.add(k)
        s = R(NAMES)
        sev = 0 if cat == "none" else (3 if cat in ("threat", "sexual", "self_harm") else 2)
        rows.append({"text": t if random.random() > 0.3 else f"{s}: {t}", "sender": s, "categories": cat, "severity": sev})
        return True

    for cat, gens in HARM.items():
        for g in gens:
            n = tries = 0
            while n < 75 and tries < 3000:
                tries += 1
                n += add(g(), cat)
    for g in SAFE:
        n = tries = 0
        while n < 95 and tries < 3000:
            tries += 1
            n += add(g(), "none")
    out = ROOT / "data_new" / "synthetic_phenomena2.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["text", "sender", "categories", "severity"])
        w.writeheader()
        w.writerows(rows)
    import collections
    print(len(rows), "rows; dropped near-test:", dropped, dict(collections.Counter(r["categories"] for r in rows)))


if __name__ == "__main__":
    main()
