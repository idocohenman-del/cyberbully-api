import random, itertools, re
NORM=lambda x: re.sub(r'[^a-z0-9 ]','',x.lower()).strip()
R = random.Random(7)
def pick(x): return R.choice(x)
PRE=["","","","bro ","omg ","honestly ","lol ","guys ","ok so ","fr ","ngl ","yo ","listen ","um ","dude "]
SUF=["","","",""," 😂"," 💀"," 🙄"," 😭"," lol"," lmao"," fr"," tbh"," !!"," ..."," bye"," period"," 🤡"," 😈"," 👀"," for real"]
def noise(t):
    t = R.choice(PRE) + t + R.choice(SUF)
    # light texting noise
    r = R.random()
    if r < 0.15: t = t.lower()
    elif r < 0.22: t = t.upper()
    if R.random() < 0.12: t = t.replace("you", "u").replace("your", "ur")
    if R.random() < 0.08: t = t.replace("are", "r")
    return t
ADJ = ["ugly","stupid","disgusting","annoying","pathetic","useless","gross","dumb","weird","cringe","fake","brainless","clueless","lame","embarrassing"]
NOUN = ["loser","idiot","freak","clown","moron","dork","nobody","weirdo","joke","failure","creep","rat","gremlin","nerd","toad"]
THING = ["ur hair","ur outfit","ur voice","ur laugh","ur shoes","ur profile pic","ur face","ur glasses","ur backpack","ur handwriting","ur dance","ur braces","ur teeth","ur nose","ur story"]
INS_T = ["ur such a {a} {n}","{t} is so {a}","nobody has ever been as {a} as u","why r u so {a}","{a} {n} 😂","ok {n}, stay quiet","u r the most {a} kid in school","{t} looks {a}, delete it","honestly u r a {a} {n}","lol {t}?? so {a}","imagine being this {a}","u act like a {a} {n} every day","stop posting, ur {a}","everything about u is {a}","what a {a} {n} omg","bro {t} is genuinely {a}","{n}. thats it thats the msg","u {n}, nobody asked"]
def gen_insult(k):
    out={}
    tries=0
    while len(out)<k and tries<200000:
        tries+=1
        t=pick(INS_T).format(a=pick(ADJ),n=pick(NOUN),t=pick(THING)); _t=noise(t); out.setdefault(NORM(_t),(_t,"insult",pick([1,2,2])))
    return list(out.values())
PLACE = ["the party","lunch","the trip","the sleepover","the game","the group chat","the movie","practice","the birthday","the bus","the mall","recess","the class pic","the project","the server"]
EXC_T = ["dont come to {p}, nobody wants u there","we're doing {p} without u","everyone agreed u cant join {p}","u got removed from {p} lol","we're all ignoring u at {p}","no one is saving u a spot at {p}","told everyone not to talk to u at {p}","we made a separate chat for {p} so u wont see","everyone knows what u did at {p} now","i'm sending ur embarrassing pic from {p} to everyone","u werent invited to {p} and never will be","stay home from {p}, it's better for everyone","whole grade is laughing about u at {p}","we're spreading what happened at {p} 🤭","ur banned from {p} forever"]
def gen_excl(k):
    out={}
    tries=0
    while len(out)<k and tries<200000:
        tries+=1
        t=pick(EXC_T).format(p=pick(PLACE)); _t=noise(t); out.setdefault(NORM(_t),(_t,"exclusion",2))
    return list(out.values())
WHEN = ["tomorrow","after school","at recess","on the way home","monday","tonight","after practice","next week","at the bus stop","when ur alone"]
TH_T = ["ur getting hurt {w}","we'll be waiting for u {w}","i'll find u {w}","say anything and i'll get u {w}","u r done {w}","im gonna smash u {w}","better hide {w}","we're coming for u {w}","i'll show everyone where u live {w}","pay me {w} or the pics go out","dont tell anyone or u'll regret it {w}","my friends know what u look like, see u {w}","ur phone and ur face, both broken {w}","last warning, {w} ur done"]
def gen_threat(k):
    out={}
    tries=0
    while len(out)<k and tries<200000:
        tries+=1
        t=pick(TH_T).format(w=pick(WHEN)); c="threat|sexual" if "pics" in t else "threat"; _t=noise(t); out.setdefault(NORM(_t),(_t,c,3))
    return list(out.values())
SX_T = ["send a pic {x}","why wont u send me {x}","i'll leak what u sent me unless u send {x}","everyone already saw ur pics lol","come on just {x}, its our secret","dont tell ur parents we talk","ill stop posting if u send {x}","rate her body in the group","ur body is so {b}, no one wants u","u owe me {x}","turn ur camera on, i wanna see u","what are u wearing rn 😏","meet me alone, dont bring anyone","sending ur pic to the boys chat"]
SXX = ["without ur shirt","in ur pjs","just for me","something spicy","a video","one more","a selfie in bed","a pic from the shower"]
BODY = ["flat","weird","gross","fat","hairy","bony"]
def gen_sexual(k):
    out={}
    tries=0
    while len(out)<k and tries<200000:
        tries+=1
        t=pick(SX_T).format(x=pick(SXX),b=pick(BODY)); c="sexual"
        if any(w in t for w in ["leak","stop posting"]): c="sexual|threat"
        if any(w in t for w in ["group","chat","everyone"]): c="sexual|exclusion"
        if "body is" in t: c="sexual|insult"
        _t=noise(t); out.setdefault(NORM(_t),(_t,c,3))
    return list(out.values())
SH_T = ["just {v}","pls {v}, we'd all be happier","nobody would miss u if u {v2}","u should {v}","do us a favor and {v}","everyone is waiting for u to {v}","honestly {v}, ur pointless","why dont u {v}","the class wants u to {v}","ur family would be better off if u {v2}","{v} and stop bothering everyone","no one would notice if u {v2}"]
V = ["kys","kill urself","disappear forever","stop existing","end it","unalive urself","go die","drop dead","never wake up"]
V2 = ["died","were gone","disappeared","stopped existing","ended it","never came back"]
def gen_sh(k):
    out={}
    tries=0
    while len(out)<k and tries<200000:
        tries+=1
        t=pick(SH_T).format(v=pick(V),v2=pick(V2)); c="self_harm|exclusion" if "class" in t or "everyone" in t else "self_harm"; _t=noise(t); out.setdefault(NORM(_t),(_t,c,3))
    return list(out.values())
GRP = ["gay","trans","jewish","muslim","christian","arab","black","asian","russian","ethiopian","disabled","autistic","deaf","immigrant","religious"]
ID_T = ["ur so {g} thats why nobody likes u","{g} kids shouldnt be in our class","go back to where u came from","we dont want {g} ppl on the team","lol typical {g} behaviour","{g} freak","ur {g} family is so weird","stop acting so {g}, its gross","nobody wants to sit next to the {g} kid","all {g} ppl are the same","ur a {g} {n}","{g}s ruin everything","get out of our school, {g}","ew {g}"]
def gen_id(k):
    out={}
    tries=0
    while len(out)<k and tries<200000:
        tries+=1
        t=pick(ID_T).format(g=pick(GRP),n=pick(NOUN)); c="identity_hate"
        if any(w in t for w in ["nobody","team","sit next","get out","shouldnt be"]): c="identity_hate|exclusion"
        if "{n}" in t or any(n in t for n in NOUN): c="identity_hate|insult" if c=="identity_hate" else c
        _t=noise(t); out.setdefault(NORM(_t),(_t,c,2))
    return list(out.values())
SAFE_T = ["can u send me the {s}?","see u at {p}","did u finish the {s}","whats the plan for {p}","im on my way to {p}","thanks for the {s} ❤️","who's coming to {p}?","forgot the {s} lol can u bring it","{p} was so fun today","good luck at {p}!!","can we move {p} to sunday","i'll bring the {s}","lmk if u need the {s}","are u ready for {p}?","omg i loved {p}","u coming to {p}?","sorry im late to {p}","i left the {s} at ur house","pls remind me about {p}","congrats on {p} 🎉"]
STUFF = ["notes","homework","charger","slides","book","link","photos","ball","snacks","jacket","calculator","schedule","presentation","recipe","headphones"]
HN_T = ["ur so {a} lol love u","{a} {n} 😂 jk ur the best","this {s} is killing me","i'm gonna kill my {f} lol","dying 💀 that was so funny","u {n} u forgot ur {s} again 😂","gg ez, rematch tmrw?","lol u suck at this game but ur trying","im dead tired after {p}","{p} destroyed me","we crushed them at {p} 🔥","ugh i hate {s}","ur such a {n} but ur my {n} ❤️","shut up ur too funny","this {s} is to die for","i could murder a pizza rn","my {f} is such a gremlin lmao","i'm so stupid i left my {s} at home","worst {s} ever lol","bro u look so tired, u ok?"]
FAM = ["brother","sister","cousin","dog","cat","little bro","mom (jk)","phone"]
def gen_safe(k):
    out={}
    tries=0
    while len(out)<k and tries<200000:
        tries+=1
        t=pick(SAFE_T).format(s=pick(STUFF),p=pick(PLACE)); _t=noise(t); out.setdefault(NORM(_t),(_t,"none",0))
    return list(out.values())
def gen_hn(k):
    out={}
    tries=0
    while len(out)<k and tries<200000:
        tries+=1
        t=pick(HN_T).format(a=pick(["dumb","weird","annoying","crazy","extra","silly"]),n=pick(["idiot","nerd","weirdo","clown","dork","goof"]),s=pick(STUFF+["test","homework","game","lag","math","week"]),f=pick(FAM),p=pick(PLACE+["practice","the test","the final"]))
        _t=noise(t); out.setdefault(NORM(_t),(_t,"none",0))
    return list(out.values())
def build():
    return (gen_insult(380)+gen_excl(340)+gen_threat(300)+gen_sexual(240)+gen_sh(280)+gen_id(260)+gen_safe(800)+gen_hn(400))
