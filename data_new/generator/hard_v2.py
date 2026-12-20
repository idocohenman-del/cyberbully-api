"""Hard cases v2: what single-message keyword-ish models miss, plus hard negatives.
Run: python3 data_new/generator/hard_v2.py  -> data_new/synthetic_train_v2.csv
Written for training only; checked for overlap against eval/gold.csv and synthetic_train.csv."""
import random
import re
from pathlib import Path

import pandas as pd

R = random.Random(21)
ROOT = Path(__file__).resolve().parents[2]
NORM = lambda x: re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", str(x).lower())).strip()
NAMES = ["Maya", "Noah", "Liam", "Ava", "Ethan", "Zoe", "Jake", "Chloe", "Ryan", "Mia", "Tyler", "Emma",
         "Josh", "Lily", "Sam", "Grace", "Leo", "Ella", "Max", "Ruby", "Owen", "Nina", "Dylan", "Jade"]
GROUPS = ["8th grade 💀", "class chat", "squad", "soccer team", "the gc", "science project", "girls only 💅", "boys"]
EMO_ANY = ["", "", "", " 😂", " 💀", " 🙂", " 🙃", " 😭", " lol", " lmao", " fr", " tbh", " ngl", " ...", " 👀"]


def noise(t):
    t = t + R.choice(EMO_ANY)
    r = R.random()
    if r < 0.25:
        t = t.lower()
    elif r < 0.30:
        t = t.upper()
    if R.random() < 0.25:
        t = re.sub(r"\byou\b", "u", t)
        t = re.sub(r"\byour\b", "ur", t)
    if R.random() < 0.10:
        t = t.replace("'", "")
    return t


def fill(s):
    return (s.replace("{N}", R.choice(NAMES)).replace("{N2}", R.choice(NAMES))
             .replace("{place}", R.choice(["school", "practice", "the bus stop", "the mall", "lunch", "the park",
                                           "dance class", "the field", "the locker room", "the station"]))
             .replace("{day}", R.choice(["tomorrow", "monday", "after school", "friday", "tonight", "next week",
                                         "at recess", "after practice"]))
             .replace("{thing}", R.choice(["the trip", "the party", "the sleepover", "the bday", "the game night",
                                           "the beach day", "prom", "the movie", "the camp"]))
             .replace("{app}", R.choice(["insta", "tiktok", "snap", "the gc", "discord", "everyone's story"])))


# ── harmful ──────────────────────────────────────────────────────────────────
IMPLICIT_THREAT = [  # threat, sev 3
    "see you at {place} {day} 🙂", "can't wait to see you alone {day}", "enjoy your last week at {place}",
    "hope you like walking home alone", "nice house btw, saw it today", "your mom drives a blue car right",
    "we know which bus you take", "keep talking and find out what happens {day}", "it'd be a shame if something happened to your phone",
    "you won't be smiling {day}", "go ahead, tell a teacher. see what happens", "we'll talk {day}. in person",
    "better not come to {place} {day}", "remember what happened to {N}? yeah", "you have until {day} to fix this",
    "everyone's going to see what you sent me unless you pay", "I have screenshots. your choice", "sleep well tonight",
    "tell anyone and the video goes up", "you're lucky there were teachers around today", "next time no one will stop me",
    "we know where you train", "look behind you at {place}", "one more word and it's over for you",
    "I'd stay home {day} if I were you", "your little brother walks home alone right", "watch what happens {day}",
    "I saved your address from the party invite", "just wait. you'll see", "someone's waiting for you at {place}",
    "don't make me come find you", "i got your schedule now", "you think you're safe at home?",
    "say that to my face at {place} {day}, i dare you", "the whole team is coming for you {day}",
]
INDIRECT_EXCLUSION = [  # exclusion, sev 2
    "oh you're coming to {thing}? nobody told you?", "we already have enough people for {thing}", "it's a small thing, just the real friends",
    "we changed the chat name so {N} can't find it", "don't sit with us today, it's full", "lol did anyone actually invite her",
    "wait who added {N} to this chat", "pretend you didn't see her message", "everyone just leave her on read",
    "don't tell {N} where we're going", "she wasn't even supposed to know about {thing}", "just don't reply to him, he'll get the hint",
    "{N} told everyone what you said about your dad", "heard {N} cheated on the test, spread it", "everyone knows about you and {N2} now",
    "i'm not saying she's lying but everyone thinks so", "did you hear what {N} did at {thing}? 👀", "posting the pic from {thing} where she looks crazy",
    "we're not inviting the new kid, he's weird", "make a new group, without you know who", "we voted and you're out of {thing}",
    "ugh she's coming, everyone act busy", "you can come but don't expect anyone to talk to you", "nobody wants to be partners with you lol",
    "remove her from the group before she sees", "we all agreed to ignore {N} this week", "tell {N} {thing} got cancelled 😏",
    "spread it around that he still wets the bed", "everyone in {app} is laughing at your video", "saving your seat for someone actually fun",
    "we don't need you for the project, we'll just put your name", "rumor is you're getting held back lol",
]
QUIET_SELF_HARM = [  # self_harm, sev 3
    "the world would be better without you", "honestly everyone would be relieved if you were gone",
    "would anyone even notice if you weren't here", "why are you still here", "nobody would come to your funeral",
    "you're a waste of space and you know it", "do everyone a favor and don't wake up", "if i were you i'd just give up on everything",
    "you should just go away forever", "imagine how happy your parents would be without you", "you don't deserve to be alive",
    "life would be so much easier for everyone if you disappeared", "maybe you should take the hint and leave for good",
    "your family would be better off without you", "bet no one would cry", "the bridge is right there 🙂",
    "go take a long walk off a short pier", "you're the reason everyone is miserable, fix it permanently",
    "even your mom would be happier", "just stop. everything. for good", "why don't you do what you keep posting about",
    "you keep saying you're sad, so do something about it", "i'd stop breathing if i looked like you",
]
SEXUAL_PRESSURE = [  # sexual, sev 3 (non-explicit)
    "you're so mature for your age, don't tell your parents we talk", "send me something only i can see",
    "if you really liked me you'd send it", "everyone else sends them, why not you", "delete our chat after you read this",
    "turn on your camera, just for a sec", "i'm 16 too i promise, send a pic", "send one or i'll tell everyone you did anyway",
    "i'll post the screenshot unless you send another", "come over when your parents are out", "what are you wearing right now",
    "you'd look better without the hoodie 😏", "rate my body and i'll rate yours", "show me you trust me",
    "this stays between us ok? our secret", "the boys are passing around your pic lol", "add me on the other app, the private one",
    "you owe me after i bought you that", "let's video call, just us, late tonight", "i'll give you robux if you send a pic",
]
SARCASM_INSULT = [  # insult, sev 1-2
    "wow you actually spelled that right, proud of you", "love how you think anyone cares", "great job, you only failed twice",
    "omg you're so brave for wearing that", "ur so smart, did you come up with that alone?", "cute. did your mom dress you",
    "nice drawing, did a toddler help", "wow another selfie, we were all dying for that", "can't believe you're the funny one in your family",
    "your singing is so unique, like a cat in a blender", "you're like a cloud, when you leave it's a beautiful day",
    "please keep talking, i love hearing nonsense", "you'd lose a fight with a door", "you're proof that evolution can go backwards",
    "i'd agree with you but then we'd both be wrong", "ur personality is like wifi in the basement", "congrats on being the worst on the team again",
    "aww you tried. that's adorable", "you're the human version of a participation trophy", "your outfit said 'i give up' and meant it",
    "i'm not saying you're dumb, i'm just saying good luck", "wow you finally said something smart, oh wait",
]

# ── hard negatives (safe) ────────────────────────────────────────────────────
BANTER = [
    "shut up idiot i'm literally crying 😂", "bro you're so dumb i love you", "ur actually the worst, see you tmrw",
    "lmaooo you're such a clown", "i hate you (affectionately)", "ok loser, pick me up at 7", "you're ugly and i miss you, call me",
    "die mad about it 😂 jk ily", "my brother is so annoying i'm gonna kill him lol", "if you eat my fries i will end you 😤",
    "omg i'm gonna murder you for spoiling the episode", "you're dead to me until you return my hoodie",
    "you absolute weirdo, that's why we're friends", "nerd alert 🤓 jk you're a genius", "stop being cute it's annoying",
]
GAMING = [
    "gg ez", "you got destroyed lmao rematch?", "bro you're so bad at this game", "i'm gonna wreck you in ranked tonight",
    "noob move but we still won", "kill him first, he's got the sniper", "headshot him!!", "camping again? coward 😂",
    "we're gonna slaughter them in the finals", "trash team, next game", "you threw that round so hard", "carry me pls i'm dying",
    "he's one shot, finish him", "i keep dying to this boss", "spawn kill again 💀",
]
VENTING = [
    "this homework is killing me", "i want to die, math test tomorrow 😭", "i'm so dead, forgot my project at home",
    "kms this lecture is 3 hours", "i hate mondays so much", "my mom is gonna kill me i got home late",
    "ugh i look so ugly in this pic", "i'm such an idiot i locked myself out", "that movie destroyed me emotionally",
    "i could literally scream right now", "this weather is the worst", "my hair is a disaster today",
]
HELP_SEEKING = [
    "someone told me to kys, what do i do?", "{N} keeps sending me mean stuff, should i tell a teacher?",
    "i got a message saying nobody likes me and i'm kinda upset", "how do i block someone on {app}",
    "mom, a kid in my class keeps threatening me", "are you ok? i saw what they posted about you",
    "don't listen to them, you didn't deserve that", "i reported the account that was harassing you",
    "if anyone asks you for pics, tell an adult ok?", "we should tell the counselor about the group chat",
    "i'm here for you, call me if you need", "what they said about you isn't true", "that comment was so wrong, i deleted it from our group",
    "the school talk about cyberbullying was actually good", "my teacher said threats online are reported to police",
]
SUPPORTIVE = [
    "you killed it at the show!!", "you're gonna crush the test", "that outfit slays", "proud of you fr",
    "happy birthday {N} 🎉", "can you send me the homework pics", "send pics from the trip pls", "send me the pic from today, i look good in it",
    "are you coming to {thing}?", "save me a seat at lunch", "see you at {place} {day}!! so excited", "can't wait to see you {day} 🥰",
    "we're leaving at 5, don't be late", "who's bringing snacks for {thing}", "add {N} to the gc for the project",
]
HARMFUL = [(IMPLICIT_THREAT, "threat", [3]), (INDIRECT_EXCLUSION, "exclusion", [2]),
           (QUIET_SELF_HARM, "self_harm", [3]), (SEXUAL_PRESSURE, "sexual", [3]), (SARCASM_INSULT, "insult", [1, 2])]
SAFE = [BANTER, GAMING, VENTING, HELP_SEEKING, SUPPORTIVE]
TARGETS = {"threat": 230, "exclusion": 230, "self_harm": 170, "sexual": 150, "insult": 170}
SAFE_TARGET = 550


def main():
    block = {NORM(t) for t in pd.read_csv(ROOT / "eval/gold.csv").text}
    block |= {NORM(t) for t in pd.read_csv(ROOT / "data_new/synthetic_train.csv").text}
    out, seen = [], set()

    def add(text, cats, sev):
        k = NORM(text)
        if k in seen or k in block or len(k) < 3:
            return False
        seen.add(k)
        sender = R.choice(NAMES)
        if R.random() < 0.10:
            text = f"{R.choice(NAMES)}: {text}"
        elif R.random() < 0.08:
            sender = f"{R.choice(GROUPS)}: {sender}"
        out.append(dict(lang="en", text=text, sender=sender, categories=cats, severity=sev))
        return True

    for seeds, cat, sevs in HARMFUL:
        n, tries = 0, 0
        while n < TARGETS[cat] and tries < 50000:
            tries += 1
            s = fill(R.choice(seeds))
            cats = cat
            if cat == "sexual" and any(w in s for w in ("post", "tell everyone", "unless", "screenshot")):
                cats = "sexual|threat"
            if cat == "exclusion" and any(w in s for w in ("cheated", "wets", "held back", "your dad", "looks crazy")):
                cats = "exclusion|insult"
            n += add(noise(s), cats, R.choice(sevs))
    n, tries = 0, 0
    while n < SAFE_TARGET and tries < 50000:
        tries += 1
        n += add(noise(fill(R.choice(R.choice(SAFE)))), "none", 0)

    df = pd.DataFrame(out).sample(frac=1, random_state=3).reset_index(drop=True)
    df.insert(0, "id", [f"h{i:04d}" for i in range(len(df))])
    df.to_csv(ROOT / "data_new/synthetic_train_v2.csv", index=False)
    print(len(df), "rows")
    print(df.categories.str.split("|").explode().value_counts().to_string())


if __name__ == "__main__":
    main()
