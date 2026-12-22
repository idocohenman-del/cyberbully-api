"""Conversation coach (Round 3): how to talk with your child about one alert.

Template-based and deterministic: no external LLM, nothing about the message is sent
anywhere, and the message text is never quoted. Built only from what the alert already
stores (categories, severity, repeated) plus an age band the guardian picks in the app.
The child's age is NOT stored on the server (minimum data): the app keeps the choice
on the guardian's phone and passes it as ?age_band=.

Pure Python, unit-tested in tests/test_round3_logic.py.
"""

from .i18n import t

AGE_BANDS = ("8-10", "11-13", "14-17")
DEFAULT_AGE_BAND = "11-13"

TONE = {
    "8-10": "Keep it short, warm and concrete. Younger children answer better to simple "
            "questions while doing something together (drawing, a walk, the car).",
    "11-13": "Be curious, not alarmed. Pre-teens worry about losing the phone or being "
             "embarrassed in front of friends, so say early that they are not in trouble.",
    "14-17": "Treat them as a partner. Teens want control over what happens next: ask what "
             "they think should happen before suggesting anything.",
}

BEFORE = [
    "Take a breath first. If you are angry or scared, wait until you are calm: your child "
    "reads your face before your words.",
    "Pick a private, unhurried moment. Side by side (a drive, cooking) often works better "
    "than face to face.",
    "Do not open by showing the phone or quoting the message. Start with how they are.",
]

AVOID = [
    "Taking the phone away as a reaction. Children stop telling adults when they fear that.",
    "\"Why didn't you tell me?\" It sounds like blame, even when you mean worry.",
    "Contacting the other child or their parents yourself before talking it over with your child.",
    "Promising to keep a secret you may not be able to keep (for example a threat or self-harm).",
]

NOT_READY = [
    "That is OK. Say you are there whenever they want, and mean it: \"My door is open, no "
    "questions, no punishment.\"",
    "Try again in a day or two, in a different setting. Short check-ins often work better than one big talk.",
    "Offer another trusted adult (an aunt, a coach, the school counselor) if talking to you feels hard.",
]

# Openers per category and age band. {app} is the app name; no message text is used.
OPENERS = {
    "insult": {
        "8-10": ["Has anyone been saying mean things to you lately?",
                 "Some kids say unkind stuff online. Has that happened to you?"],
        "11-13": ["How are things in your chats lately? Anyone being a pain?",
                  "I've heard {app} can get pretty harsh. Is it ever like that for you?"],
        "14-17": ["How are things with people online lately? You can be honest, I won't freak out.",
                  "Is there anything going on in {app} you'd want a second opinion on?"],
    },
    "exclusion": {
        "8-10": ["Who did you play with today? Was anyone left out?",
                 "Do you ever feel left out by your friends?"],
        "11-13": ["How's your friend group these days? Things okay in the group chats?",
                  "Being left out of a group is really hard. Has anything like that happened?"],
        "14-17": ["You seem a bit off lately. Is something going on with your friends?",
                  "Friend groups shift a lot at your age. How is yours?"],
    },
    "threat": {
        "8-10": ["Has anyone said they would hurt you or someone you love?",
                 "If someone ever scared you online, you can always tell me. Has that happened?"],
        "11-13": ["I want to check something important with you: has anyone threatened you, online or at school?",
                  "If someone said something scary to you, I'd want to help, not punish. Has that happened?"],
        "14-17": ["I need to ask you straight, because I care: has anyone threatened you?",
                  "Is anyone making you feel unsafe, online or off it?"],
    },
    "sexual": {
        "8-10": ["Has anyone online asked you for pictures or said things about your body?",
                 "Remember our rule: no secrets about touching or pictures. Has anyone asked you to keep one?"],
        "11-13": ["Has anyone online sent you something sexual or asked you for photos?",
                  "If someone pressures you for pictures, it is never your fault. Has that happened?"],
        "14-17": ["Has anyone been pressuring you for pics or saying sexual stuff you didn't want?",
                  "Whatever happened, you're not in trouble. Has someone been crossing a line with you?"],
    },
    "self_harm": {
        "8-10": ["Has anyone told you to hurt yourself?",
                 "How are you feeling inside lately? Sad, worried, angry?"],
        "11-13": ["Has anyone said something to you about hurting yourself?",
                  "Sometimes people feel so low they think about hurting themselves. Have you ever felt that way?"],
        "14-17": ["I want to ask you directly, because it matters: have you been thinking about hurting yourself?",
                  "Has anyone been telling you to hurt yourself or that people would be better off without you?"],
    },
    "identity_hate": {
        "8-10": ["Has anyone made fun of you for who you are or where our family comes from?",
                 "Some people say hurtful things about how others look or pray. Has that happened to you?"],
        "11-13": ["Has anyone been attacking you for who you are? That is never okay.",
                  "Have you seen hateful stuff aimed at you or your friends lately?"],
        "14-17": ["Has anyone been coming at you for who you are? I'm on your side, whatever it is.",
                  "Hate online can really wear you down. Is any of it aimed at you?"],
    },
    "bullying": {
        "8-10": ["Is anyone being unkind to you online?"],
        "11-13": ["How are things in your chats lately?"],
        "14-17": ["Anything going on online you'd want to talk through?"],
    },
}

LISTEN_FOR = {
    "insult": ["Whether it is one moment of banter or a pattern from the same people.",
               "Whether it is spreading (screenshots, other kids joining in)."],
    "exclusion": ["Whether a whole group is involved and whether it continues at school.",
                  "Changes in sleep, appetite or wanting to go to school."],
    "threat": ["Specifics: a time, a place, a weapon, or knowledge of where your child lives or studies.",
               "Whether the person is someone they know in real life."],
    "sexual": ["Whether the sender is an adult or a stranger, and whether images were already shared.",
               "Threats to share images (sextortion): this is a crime and not your child's fault."],
    "self_harm": ["Any plan, means or timing. Take every mention seriously.",
                  "Hopeless language: \"no point\", \"better without me\"."],
    "identity_hate": ["Whether it comes from classmates (the school must act) or strangers (report and block).",
                      "Whether your child is starting to believe it."],
    "bullying": ["Who is involved and whether it keeps happening."],
}

NEXT_STEPS = {
    "insult": ["Agree together: ignore, mute, block or report. Let your child choose where possible.",
               "If it keeps happening, take screenshots before blocking."],
    "exclusion": ["Help your child find one friendly person to lean on, online or offline.",
                  "If classmates are involved, a calm message to the homeroom teacher can help."],
    "threat": ["Save evidence (screenshots with names and dates) before anything is deleted.",
               "If the threat is specific or your child is scared, contact the school and the police today."],
    "sexual": ["Save evidence, block the sender and report the account to the platform.",
               "If an adult is involved or images are being used as a threat, contact the police. "
               "Do not forward the images to anyone, including yourself."],
    "self_harm": ["Stay with your child and remove easy access to means of self-harm.",
                  "Get professional help today: your family doctor, a mental-health hotline or emergency services."],
    "identity_hate": ["Report the account to the platform; if it is a classmate, tell the school in writing.",
                      "Remind your child that the problem is the sender's views, not who they are."],
    "bullying": ["Agree on a next step together: block, report or tell a teacher."],
}

REPEATED_STEP = ("This sender keeps going. Blocking them and keeping screenshots is reasonable even "
                 "if your child says it is fine.")

# Israel first (the app's default timezone); generic advice for everywhere else.
RESOURCES = [
    {"name": "ERAN emotional first aid", "contact": "1201", "region": "IL",
     "when": "Your child (or you) needs someone to talk to, any time."},
    {"name": "National Child Online Protection Center", "contact": "105", "region": "IL",
     "when": "Online harm to a child: bullying, sextortion, threats."},
    {"name": "Police", "contact": "100", "region": "IL", "when": "Immediate danger."},
    {"name": "Local emergency number", "contact": "112", "region": "any",
     "when": "Immediate danger, outside Israel."},
]

URGENT_CATEGORIES = ("threat", "sexual", "self_harm")

PRIVACY = ("Generated on our server from the alert's category only. The message is not quoted "
           "and nothing is sent to any other service.")


def _band(age_band) -> str:
    return age_band if age_band in AGE_BANDS else DEFAULT_AGE_BAND


def _dedupe(items):
    out = []
    for x in items:
        if x not in out:
            out.append(x)
    return out


def coach(categories, severity: int = 2, repeated: bool = False, age_band: str = None,
          source_app: str = None, lang: str = "en") -> dict:
    """Talking points for one alert. Categories come from the alert; nothing else.
    `lang`: 'en' (default) or 'he' for every text field."""
    band = _band(age_band)
    cats = [c for c in (categories or []) if c in OPENERS] or ["bullying"]
    app = (source_app or "").strip() or t(lang, "that app")
    severity = int(severity or 2)
    urgent = severity >= 3 or any(c in URGENT_CATEGORIES for c in cats)

    openers, listen, steps = [], [], []
    for c in cats:
        openers += [t(lang, o).replace("{app}", app) for o in OPENERS[c][band]]
        listen += [t(lang, x) for x in LISTEN_FOR.get(c, [])]
        steps += [t(lang, x) for x in NEXT_STEPS.get(c, [])]
    if repeated:
        steps.append(t(lang, REPEATED_STEP))

    urgent_note = None
    if "self_harm" in cats:
        urgent_note = t(lang, "Talk today, in person. Asking directly about self-harm does not put the idea in "
                              "their head; it shows them they can tell you. If you think they are in danger, "
                              "call emergency services.")
    elif "threat" in cats or "sexual" in cats:
        urgent_note = t(lang, "Talk today. Keep evidence before anything is deleted, and do not hesitate to "
                              "involve the police: this is what they are there for.")
    elif urgent:
        urgent_note = t(lang, "This was rated high risk. Try to talk today rather than waiting for the weekend.")

    resources = RESOURCES if urgent else [r for r in RESOURCES if r["contact"] in ("1201", "105")]
    return {
        "age_band": band,
        "age_bands": list(AGE_BANDS),
        "categories": cats,
        "urgent": urgent,
        "urgent_note": urgent_note,
        "tone": t(lang, TONE[band]),
        "before_you_start": [t(lang, x) for x in BEFORE],
        "openers": _dedupe(openers)[:4],
        "listen_for": _dedupe(listen)[:4],
        "avoid": [t(lang, x) for x in AVOID],
        "next_steps": _dedupe(steps)[:5],
        "if_not_ready": [t(lang, x) for x in NOT_READY],
        "resources": [{**r, "name": t(lang, r["name"]), "when": t(lang, r["when"])} for r in resources],
        "privacy": t(lang, PRIVACY),
    }
