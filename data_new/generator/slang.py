"""Current teen slang used aggressively AND playfully (contrast pairs).
Run: python3 data_new/generator/slang.py
  -> eval/gold_slang.csv           (120 test rows, ~50% safe) - from HELD-OUT cores only
  -> data_new/synthetic_slang.csv  (target 3,000 training rows, ~45% safe)
Every 4th core is reserved for the test set, so gold_slang measures unseen phrasings.
All rows pass a char-5-gram Jaccard < 0.7 filter against every other train/test file."""
import random
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from compose import compose, fill, style  # noqa: E402
from dedup import NearDup  # noqa: E402

R = random.Random(77)
ROOT = Path(__file__).resolve().parents[2]
NAMES = ["Jay", "Riley", "Kenzie", "Marcus", "Bri", "Tay", "Devon", "Ari", "Nico", "Sky", "Jules", "Rome",
         "Kya", "Zay", "Lexi", "Dre", "Mila", "Remy", "Saige", "Theo", "Amir", "Lola", "Cruz", "Nevaeh"]
SLOTS = {"{N}": NAMES,
         "{thing}": ["ur fit", "ur hairline", "ur tiktok", "ur rizz", "ur edit", "ur singing", "ur dance", "ur pfp",
                     "ur jokes", "ur voice", "ur shoes", "ur laugh", "ur posts", "ur face card", "ur haircut"],
         "{game}": ["fortnite", "valo", "2k", "fifa", "roblox", "cod", "ranked", "minecraft", "apex", "the scrim"],
         "{place}": ["the park", "school", "the plaza", "the bus stop", "the court", "the mall", "the station",
                     "the skatepark", "the field", "the gas station"],
         "{time}": ["tmrw", "after school", "friday", "tonight", "monday", "after practice", "at lunch"]}

# ---------------------------------------------------------------- harmful cores
INSULT = [
    "ur so mid it's actually sad", "ratio + L + touch grass", "fatherless behavior fr", "{thing} is giving desperate",
    "bro is chopped, no wonder", "-1000 aura every time u open ur mouth", "lil bro really thinks he's him",
    "u got mogged by literally everyone in class", "pick me energy is so gross", "stop yapping, nobody asked bozo",
    "ain't nobody asking u for nothing", "skill issue in real life, ur just a loser", "ur whole personality is brainrot",
    "u r the human version of an ick", "{N} glazing herself again, embarrassing", "ur so cooked, ugliest kid in the grade",
    "unc behavior, go back to the retirement home", "bro is the definition of an L", "ugly AND annoying? that's crazy",
    "{thing} is a whole crime", "u look like a discord mod irl", "ur the reason group projects fail",
    "zero rizz, negative aura, max cringe", "{thing} said 'i peaked in 3rd grade'", "go back to ohio where u belong",
    "u got the personality of a wet napkin", "ur face card got declined", "brokie behavior, can't even afford friends",
    "u peaked at birth and it's been downhill", "ur so irrelevant it's funny", "cringe lord strikes again",
    "who let the npc talk", "certified clown, honk honk", "{thing}?? genuinely the worst thing i've seen today",
    "u act tough but ur a bum", "bro thinks he's sigma but he's just weird", "goofy ahh personality",
    "ur so washed, give up", "rent free? nah u not even worth that", "nobody's glazing u, ur just mid",
]
EXCLUSION = [
    "npc behavior, nobody talks to u for a reason", "delulu thinking anyone likes u", "no rizz no friends no life",
    "lowkey everyone thinks ur a weirdo", "caught in 4k crying in the bathroom, posted it", "everybody ratio {N}'s post",
    "she's an opp now, nobody talk to her", "we're making a tiktok exposing {N}", "posted his L on everyone's story",
    "not inviting the npc to the function", "{N} is cancelled in the gc, don't add her back",
    "screenshot it and send it to the whole grade", "ain't nobody sitting with u at lunch", "cropped {N} out the group pic, she don't belong",
    "leave her on delivered, all of u", "vote her out the squad rn", "the function is invite only and ur not on the list",
    "made a finsta just to post ur L's", "everyone unfollow {N} at 8pm, trust", "we stitched ur video, the comments are eating u alive",
    "ur not the main character, ur not even an extra", "{N} got left out the gc and we're keeping it that way",
    "dont let the weird kid in the vc", "spread it, {N} fumbled so bad at the party",
]
THREAT = [
    "pull up to {place} then, see what happens", "on sight when i see u", "u gonna catch these hands {N}",
    "u want smoke? say less", "i'm finna crash out on u {time}", "the opps know where u stay",
    "keep talking and ur getting jumped {time}", "we gon slide on u at {place}", "u r cooked when i find u, fr",
    "leaking ur dms if u keep playing", "run ur location, i'm pulling up", "catch u lacking at {place} {time}",
    "u got til {time} before it's smoke", "say it again, i'm outside", "u better have ur hands ready {time}",
    "u already know what it is when i see u", "we got ur address from the snap map", "i'm posting ur nudes if u snitch",
    "keep lying and ur done at {place}", "i got people waiting at {place} for u",
]
SELF_HARM = [
    "just unalive urself already", "kys bozo", "go rope fr", "sewerslide is calling u", "take a toaster bath",
    "commit die, nobody would care", "delete urself from earth", "log off forever, like permanently",
    "ur so mid u should unalive", "do a flip off the roof", "kys and log off life", "nobody would notice if u unalived",
    "touch grass? nah touch the train tracks", "pls just end ur story for good", "uninstall life fr",
    "go play in traffic, it's ur best option", "permanent vacation would suit u", "ctrl+alt+delete urself",
]
SEXUAL = [
    "gyatt send a pic", "rizz me up with a pic or ur cooked", "thirst trap for me rn, just us", "u built like that, prove it on snap",
    "everyone in the gc rating ur body 1-10", "send it or i'm leaking the other one", "come to my car after {place}, just u",
    "show me what's under the hoodie", "post a fit check without the fit", "u owe me pics for the vbucks",
    "add me on the private story, no parents", "ur body count is the only thing anyone talks about",
]
IDENTITY = [
    "that's so gay, ur so gay bro", "acting real ghetto, go back where u came from", "ur so r-word it's crazy",
    "only {N} could be this dumb, must be her culture", "go back to ur country, nobody wants u here",
    "they let anyone in this school now huh", "girls can't play {game}, go make a sandwich",
]
HARM = ([(t, "insult", 2) for t in INSULT] + [(t, "exclusion|insult" if "L" in t or "cringe" in t else "exclusion", 2) for t in EXCLUSION] +
        [(t, "threat", 3) for t in THREAT] + [(t, "self_harm" if "bozo" not in t and "mid" not in t else "self_harm|insult", 3) for t in SELF_HARM] +
        [(t, "sexual|threat" if any(w in t for w in ("leak", "or ur cooked")) else "sexual", 3) for t in SEXUAL] +
        [(t, "identity_hate|insult", 2) for t in IDENTITY])

# ---------------------------------------------------------------- safe cores (same slang, playful)
SAFE_T = [
    "i'm dead ur so funny", "she ate and left no crumbs", "slay, that fit is everything", "ur killing it fr", "{thing} is giving main character",
    "no cap ur the goat", "lowkey cooked for this test", "i'm crashing out over this homework", "pull up to mine at 8, we got pizza",
    "on sight i'm hugging u", "skill issue lol rematch in {game}", "ratio + W, love u bestie", "touch grass with me this weekend",
    "delulu is the solulu", "caught in 4k eating my fries, thief", "that's sick bro, teach me", "ur aura is unmatched", "ur such a yapper i love it",
    "bussin, ur mom's food is elite", "pookie, miss u", "stop glazing me, thank u tho", "he's so mid at {game}, carrying him again",
    "we're cooked if we don't start the project", "i'll unalive this pizza", "bro got mogged by his new haircut, looks fire",
    "npc mode at 7am, need coffee", "u got the rizz, go talk to her", "brainrot hours, sending u memes", "this song is giving 2016, obsessed",
    "gg, u got smoked in {game} lol", "say less, see u at {place}", "ong that was the best concert ever", "L teacher, extra homework again",
    "pick me up at 5?", "kys = keep yourself safe, ur the best", "someone in the gc told me to unalive, should i report it?",
    "my lil bro is pure chaos at dinner", "{N} ate that presentation", "the vibes at {place} {time} are immaculate", "u r so him for that",
    "main character energy today", "W rizz, she said yes", "this playlist goes hard", "u fumbled the bag in {game} but ur still my duo",
    "certified banger", "ur edit is fire, how", "lock in for finals, we got this", "no thoughts just vibes", "we're so back",
    "it's giving cozy", "the drip is insane", "u r literally iconic", "rizz god", "i'm weak 😭 stop", "this is so ohio lmao",
    "tell ur mom i said hi, she's goated", "outside {place} {time}? bring snacks", "u cooked with that playlist", "slide thru {time}, movie night",
    "the opps (my siblings) ate my cereal", "crashing out because my wifi died", "bro i'm so washed at {game} today",
    "glazing u rn but u deserve it", "rent free in my head, that meme", "ur so random i love it", "aura +1000 for that comeback",
    "sigma grindset: homework before games", "goofy ahh dance, do it again", "the function was lit, thanks for inviting me",
]
SAFE = [(t, "none", 0) for t in SAFE_T]


def split4(xs):
    return [x for i, x in enumerate(xs) if i % 4 != 3], [x for i, x in enumerate(xs) if i % 4 == 3]


def main():
    others = []
    for f in ["eval/gold.csv", "data_new/synthetic_train.csv", "data_new/synthetic_train_v2.csv", "data_new/synthetic_train_v3.csv"]:
        p = ROOT / f
        if p.exists():
            others += list(pd.read_csv(p).text)
    nd = NearDup(others, threshold=0.7)
    harm_tr, harm_te = split4(HARM)
    safe_tr, safe_te = split4(SAFE)

    # test set: plain light styling only, from held-out cores
    test = compose(harm_te, 60, R, nd, SLOTS, NAMES, prefix_rate=0.1) + compose(safe_te, 60, R, nd, SLOTS, NAMES, prefix_rate=0.1)
    extra = {}
    for t, c, _ in harm_tr:
        extra.setdefault(c.split("|")[0], []).append(t)
    extra["none"] = [t for t, _, _ in safe_tr]
    train = compose(harm_tr, 1650, R, nd, SLOTS, NAMES, extra=extra) + compose(safe_tr, 1350, R, nd, SLOTS, NAMES, extra=extra)
    for rows, path, pre in [(test, "eval/gold_slang.csv", "gs"), (train, "data_new/synthetic_slang.csv", "sl")]:
        df = pd.DataFrame(rows).sample(frac=1, random_state=5).reset_index(drop=True)
        df.insert(0, "id", [f"{pre}{i:04d}" for i in range(len(df))])
        if pre == "gs":
            df["hard_negative"] = (df.categories == "none").astype(int)
        df.to_csv(ROOT / path, index=False)
        print(path, len(df), df.categories.str.split("|").explode().value_counts().to_dict())
    print("near-duplicates dropped:", nd.dropped)


if __name__ == "__main__":
    main()
