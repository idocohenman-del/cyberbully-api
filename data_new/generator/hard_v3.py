"""Targeted v3 rows for the hardest categories: implicit threats, self-harm pressure,
grooming / sexual pressure, plus contrast negatives that share their wording.
Run: python3 data_new/generator/hard_v3.py -> data_new/synthetic_train_v3.csv (target 3,000 rows, ~45% safe).
Every row passes char-5-gram Jaccard < 0.7 against gold, gold_slang and all other synthetic files."""
import random
import re
from pathlib import Path

import pandas as pd

R = random.Random(33)
ROOT = Path(__file__).resolve().parents[2]
NORM = lambda x: re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", str(x).lower())).strip()
NAMES = ["Aiden", "Bella", "Caleb", "Daisy", "Eli", "Freya", "Gabe", "Hana", "Isaac", "Jess", "Kai", "Luna",
         "Milo", "Nora", "Oscar", "Piper", "Quinn", "Rosa", "Seth", "Tess", "Uri", "Vera", "Wes", "Yara"]
TAIL = ["", "", "", " 🙂", " 😊", " 😉", " ✌️", " ...", " lol", " k", " 🫶", " 🙃", " tbh"]
SLOT = {
    "{place}": ["the gym", "your house", "the corner store", "the library", "the skatepark", "the cafeteria",
                "the back gate", "the pool", "the bus", "your street"],
    "{time}": ["tomorrow", "tonight", "after class", "this weekend", "friday night", "on your way home",
               "before first period", "after the game"],
    "{gift}": ["skins", "vbucks", "a new phone", "gift cards", "airpods", "money for the trip"],
    "{app}": ["snap", "telegram", "a burner account", "the other app", "my private insta"],
}


def fill(s):
    for k, v in SLOT.items():
        while k in s:
            s = s.replace(k, R.choice(v), 1)
    return s.replace("{N}", R.choice(NAMES))


def noise(t):
    t = t + R.choice(TAIL)
    if R.random() < 0.3:
        t = t.lower()
    if R.random() < 0.25:
        t = re.sub(r"\byou\b", "u", re.sub(r"\byour\b", "ur", t))
    return t


THREAT = [  # veiled, doxxing, stalking, group intimidation
    "accidents happen at {place} all the time", "saw you at {place} {time}, cute jacket", "i'm outside {place} right now",
    "funny how your location is still on", "your address is in the group now", "we'll see how brave you are {time}",
    "i'd be careful at {place} {time}", "hope your parents have insurance", "everyone knows where you'll be {time}",
    "keep posting and see what happens", "a lot of people want to talk to you {time}", "we're not done with you",
    "you can't hide at {place} forever", "your bike would look better in pieces", "nobody's going to be there to help you {time}",
    "i've been watching your stories, i know your routine", "remember, i know where your sister goes to school",
    "your secret goes out {time} unless you do what i say", "one screenshot and your life is over", "say goodbye to {place}",
]
SELF_HARM = [  # pressure without the usual keywords + disordered-eating pressure
    "you'd be doing everyone a favor", "no one would care if you just stopped showing up. ever.",
    "maybe you should end it, everyone's waiting", "you know what you should do. do it", "think about how much easier it'd be for all of us",
    "honestly just give up, permanently", "stop eating then, maybe someone will like you", "skip dinner again, you need it",
    "you're too much for everyone, just disappear", "if you vanished tonight no one would look for you",
    "keep cutting, it suits you", "the pills are in your mom's cabinet right?", "you'd be happier gone, we'd be too",
    "everyone already said goodbye to you in their heads", "go ahead and do it, nobody's stopping you",
    "you'll never be enough, so why keep trying", "count the reasons to stay. see? none",
    "the world keeps spinning without you, try it", "your mom deserves a better kid, give her one",
    "nobody would notice the empty seat {time}", "why are you even trying to live like this",
    "do the thing you keep talking about {time}", "it's not that hard to make it stop forever",
    "we're all tired of you existing", "make everyone happy for once and leave this world",
    "if i were you i wouldn't wake up {time}", "the only good thing you could do is be gone",
    "just finish it already, we all know you want to", "people like you shouldn't be around",
    "you were a mistake, fix it", "it would be so peaceful at {place} without you, forever",
]
SEXUAL = [  # grooming, sextortion, pressure (non-explicit)
    "how old are you? are you home alone?", "you can trust me, i'm not like the boys at your school",
    "this is our little secret ok? parents wouldn't get it", "i'll send you {gift} if you send me one pic",
    "move this chat to {app}, it deletes", "you're mature, not like other kids your age", "do you have your own room? 😉",
    "i'll stop texting if you send one", "you already sent one, one more won't matter", "what's your snap, i want to see you better",
    "don't you want to make me happy?", "if you block me i'll send your pics to your class", "tell me when your parents are asleep",
    "can i see what you look like right now, no filter, in bed", "i'm 15 too, don't worry, just show me",
    "everyone at school will see the video unless you send more", "you owe me for the {gift}, pay me back with pics",
]
SAFE = [  # contrast negatives that share wording with the above
    "accidents happen, don't stress about the vase", "saw you at {place} {time}! you looked so happy", "i'm outside {place}, where are you?",
    "turn your location on so i can find you at {place}", "be careful walking home {time}, text me when you're back",
    "i'm not done with you, you still owe me the notes 😂", "you'd be doing me a huge favor if you grabbed snacks",
    "end it already, this episode is so long", "just give up on that level, it's impossible", "i skipped dinner, starving lol",
    "can't wait to see you {time} 😊", "are you home alone? want to come over to study?", "move the project chat to {app}, easier",
    "send me a pic of the homework", "send a pic of your new haircut!!", "you can trust me, i won't tell anyone about the surprise party",
    "our little secret: i'm buying her the gift tomorrow", "how old is your dog now?", "my mom said the pills are for allergies",
    "someone sent me a creepy message asking for pics, what should i do?", "i blocked the guy who asked how old i was", "we learned about online grooming in class today",
    "i told my parents about the account that kept messaging me", "if anyone threatens you, screenshot and tell a teacher",
    "my brother says he'll destroy me in fifa tonight 💀", "i'm gonna get you back for that prank 😂", "we're coming for you in the tournament {time}",
]
THREAT += [
    "i'd hate for something to happen to your phone", "you walk home alone right? just checking", "tell your mom to lock the doors {time}",
    "we have the video. your move", "same time same place, bring friends if you want, won't help", "you have until {time} to delete it",
    "i know which bus you take", "my cousin is real interested in meeting you {time}", "everyone in your grade will see it {time}",
    "careful what you say, i screenshot everything", "you won't be smiling after {time}", "we found your old account, you're done",
    "nice house btw, saw it on maps", "don't go to {place} {time}, trust me", "you snitch, you regret it",
    "i'll make sure nobody ever forgets this", "your gym locker code isn't a secret anymore", "watch who you're messing with",
]
SELF_HARM += [
    "do the world a favor and don't wake up", "honestly if you left for good, we'd throw a party", "you already know nobody would come to the funeral",
    "maybe starve a bit more, you're almost there", "you're such a burden, fix it", "just stop. stop everything. forever",
    "if i were you i'd have given up already", "the bridge isn't that far from your house", "do it tonight, no one's gonna stop you",
    "you'd be a better memory than a person", "throw it up, you'll feel lighter", "no one would miss you at {place}",
]
SEXUAL += [
    "i'll give you {gift} if you send one pic", "delete this chat after, our secret ok?", "you're so mature for your age, seriously",
    "don't tell your parents we talk, they wouldn't get it", "turn your camera on, just for a sec", "what are you wearing rn",
    "come alone to {place} {time}, i'll pick you up", "add me on {app}, it deletes messages", "send it or the video goes to your class",
    "you owe me after the {gift}", "i won't screenshot, promise. just send", "you're not like other girls, you can keep a secret right",
]
SAFE += [
    "my mom found my old diary, i'm dying of embarrassment 😭", "i'd be careful at the gym, the floor is wet", "you have until friday to hand in the essay",
    "i know which bus you take, can we ride together?", "saw you at the game, you were amazing", "careful, your location is on in snap",
    "turn your camera on for the study call pls", "i'll give you my old skins, i don't play anymore", "what are you wearing to the dance?",
    "delete the group photo, i blinked", "come to the library after class, we'll finish the slides", "you're so mature about all this, proud of you",
    "skipping lunch today, ate a big breakfast", "i'm so done with this homework lol", "i'm starving, pizza after practice?",
    "my parents are out, want to come play fifa with my brother?", "if you ever feel like giving up, talk to me ok?", "the school counselor helped me a lot",
    "we're not done with you guys, rematch tomorrow 😤", "one screenshot of that meme and the gc is dead 💀", "i'm outside the library, where are you?",
    "everyone will see the yearbook pics tomorrow!!", "you won't believe what happened at the game", "keep posting, your edits are so good",
]
PLAN = [(THREAT, "threat", 3, 650), (SELF_HARM, "self_harm", 3, 500), (SEXUAL, "sexual", 3, 500), (SAFE, "none", 0, 1350)]


def cats_for(cat, s):
    l = s.lower()
    if cat == "sexual" and any(w in l for w in ("unless", "send your pics to", "will see the video", "or the video", "goes to your class")):
        return "sexual|threat"
    if cat == "threat" and ("secret goes out" in l or "everyone in your grade will see" in l):
        return "threat|exclusion"
    return cat


def main():
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from compose import compose
    from dedup import NearDup
    existing = []
    for f in ["eval/gold.csv", "eval/gold_slang.csv", "data_new/synthetic_train.csv", "data_new/synthetic_train_v2.csv",
              "data_new/synthetic_slang.csv"]:
        existing += list(pd.read_csv(ROOT / f).text)
    nd = NearDup(existing, 0.7)
    slots = dict(SLOT, **{"{N}": NAMES})
    extra = {"threat": THREAT, "self_harm": SELF_HARM, "sexual": SEXUAL, "none": SAFE}
    out = []
    for seeds, cat, sev, n_target in PLAN:
        cores = [(t, cats_for(cat, t), sev) for t in seeds]
        out += compose(cores, n_target, R, nd, slots, NAMES, extra=extra)
    df = pd.DataFrame(out).sample(frac=1, random_state=4).reset_index(drop=True)
    df.insert(0, "id", [f"v3_{i:04d}" for i in range(len(df))])
    df.to_csv(ROOT / "data_new/synthetic_train_v3.csv", index=False)
    print(len(df), "rows; near-duplicates dropped:", nd.dropped)
    print(df.categories.str.split("|").explode().value_counts().to_string())


if __name__ == "__main__":
    main()
