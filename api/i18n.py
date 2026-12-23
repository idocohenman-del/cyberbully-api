"""Hebrew for the text the server writes for people (pushes, explanations, coach, reports).

English stays the default and the fallback. Every English sentence the app can show is a
template; HE maps that exact English template to its Hebrew one, with the same {named}
placeholders (tests/test_i18n.py checks both). A template missing from HE is sent in
English, never as an error.

  t(lang, "{name}'s phone ...", name=name)

Where the language comes from:
  * HTTP responses: the request's Accept-Language header (get_lang dependency);
  * pushes: the recipient's stored users.language ("en"/"he"), set by PUT /auth/fcm-token
    (body `language`, else Accept-Language) and on login. None = English.

Not translated on purpose: category keys, enum values, ids, log lines and HTTPException
details (the app maps those itself).
"""
from fastapi import Request

SUPPORTED = ("en", "he")
DEFAULT = "en"


def normalize(lang) -> str:
    """'he', 'he-IL', 'iw' -> 'he'; anything else (None, 'en-US', 'fr', junk) -> 'en'."""
    if not isinstance(lang, str):
        return DEFAULT
    base = lang.strip().lower().replace("_", "-").split("-")[0]
    return "he" if base in ("he", "iw") else DEFAULT


def lang_from_header(accept_language) -> str:
    """The first supported language in an Accept-Language header, else English.
    Order counts, not q-values: phones send their preferred language first."""
    if not accept_language or not isinstance(accept_language, str):
        return DEFAULT
    for part in accept_language.split(","):
        tag = part.split(";")[0].strip().lower().replace("_", "-").split("-")[0]
        if tag in ("he", "iw"):
            return "he"
        if tag == "en":
            return "en"
    return DEFAULT


def header_lang(request: Request):
    """FastAPI dependency: 'en'/'he' from Accept-Language, or None when the header is absent
    (so callers can tell "no preference sent" from "English")."""
    value = request.headers.get("accept-language") if request is not None else None
    return lang_from_header(value) if value else None


def get_lang(request: Request) -> str:
    """FastAPI dependency: the response language for this request ('en' or 'he')."""
    return header_lang(request) or DEFAULT


def user_lang(user) -> str:
    """The stored push language of a user (None/unknown -> 'en')."""
    return normalize(getattr(user, "language", None))


def t(lang, en_template: str, **kw) -> str:
    """The template in `lang` (English when lang is not 'he' or the Hebrew is missing),
    then .format(**kw). Without kw the template is returned as is."""
    s = HE.get(en_template, en_template) if lang == "he" else en_template
    return s.format(**kw) if kw else s


def localized(title, body=None):
    """Push text as a function of the language. `title` is either a callable
    lang -> (title, body) or a plain string (then the same title/body for everyone)."""
    if callable(title):
        return title
    return lambda lang: (title, body)


# Category display names (the keys stay English everywhere else).
CATEGORY_HE = {
    "insult": "עלבון", "exclusion": "הדרה", "threat": "איום", "sexual": "תוכן מיני",
    "self_harm": "פגיעה עצמית", "identity_hate": "שנאה על רקע זהות", "bullying": "בריונות",
}


def category_name(lang, cat: str) -> str:
    if lang == "he" and cat in CATEGORY_HE:
        return CATEGORY_HE[cat]
    return (cat or "").replace("_", " ")


# English template -> Hebrew template. Same {placeholders}; plural forms are separate keys.
HE: dict = {
    # ── pushes: alerts ────────────────────────────────────────────────────────
    "Cyberbullying alert": "התראה על בריונות ברשת",
    "URGENT: Cyberbullying alert": "דחוף: התראה על בריונות ברשת",
    "{name} received {what} on {app}": "{name} קיבל/ה {what} ב-{app}",
    "{name} received {what} (repeatedly) on {app}": "{name} קיבל/ה {what} (שוב ושוב) ב-{app}",
    "{name} received {what} on an app": "{name} קיבל/ה {what} באפליקציה",
    "{name} received {what} (repeatedly) on an app": "{name} קיבל/ה {what} (שוב ושוב) באפליקציה",
    "{a} and {b}": "{a} ו{b}",
    "insults": "עלבונות",
    "exclusion": "הדרה",
    "a threat": "איום",
    "threats": "איומים",
    "sexual harassment": "הטרדה מינית",
    "self-harm pressure": "לחץ לפגיעה עצמית",
    "hate speech": "דברי שנאה",
    "bullying": "בריונות",
    "Your child": "הילד/ה שלכם",
    "your child": "הילד/ה שלכם",
    "Child": "ילד/ה",
    "Test alert": "התראת בדיקה",
    "{name}'s phone: protection is connected. This was only a test.":
        "הטלפון של {name}: ההגנה מחוברת. זו הייתה רק בדיקה.",
    'TEST: {name} pressed "Test protection". This is not a real message.':
        'בדיקה: {name} לחץ/ה על "בדיקת הגנה". זו לא הודעה אמיתית.',

    # ── pushes: check-ins and help ───────────────────────────────────────────
    "{name} checked in": "{name} שואל/ת מה שלומך",
    "Tap to reply": "אפשר להקיש כדי לענות",
    "Your guardian": "ההורה שלך",
    "{name} is OK": "{name} בסדר",
    "{name} would like to talk": "{name} רוצה לדבר",
    "URGENT: {name} needs help": "דחוף: {name} צריך/ה עזרה",
    "Open the app to see the reply": "אפשר לפתוח את האפליקציה כדי לראות את התשובה",
    'They pressed "I need help". Open the app.': 'נלחץ הכפתור "אני צריך/ה עזרה". כדאי לפתוח את האפליקציה.',
    # check-in templates (the guardian sends them; the child reads them)
    "Just thinking of you. How is your day going?": "רק רציתי לשאול מה שלומך. איך עובר היום?",
    "Hey, I'm here if you ever want to talk about anything.": "היי, אני כאן אם בא לך לדבר על משהו, תמיד.",
    "How are things with your friends lately?": "מה המצב עם החברים שלך לאחרונה?",
    "Want to spend some time together later? Your pick.": "בא לך שנבלה קצת יחד אחר כך? הבחירה שלך.",
    "Just wanted to say I'm proud of you.": "רק רציתי להגיד שאני גאה בך.",

    # ── pushes: daily summary, catch-up, protection health ───────────────────
    "Daily summary": "סיכום יומי",
    "No alerts today.": "אין התראות היום.",
    "Daily summary: 1 alert": "סיכום יומי: התראה אחת",
    "Daily summary: {n} alerts": "סיכום יומי: {n} התראות",
    "Weekly summary": "סיכום שבועי",
    "This week: no alerts — tap for the summary": "השבוע: אין התראות — אפשר להקיש לסיכום",
    "This week: 1 alert — tap for the summary": "השבוע: התראה אחת — אפשר להקיש לסיכום",
    "This week: {n} alerts — tap for the summary": "השבוע: {n} התראות — אפשר להקיש לסיכום",
    "This week: 1 alert (high risk) — tap for the summary": "השבוע: התראה אחת (בסיכון גבוה) — אפשר להקיש לסיכום",
    "This week: {n} alerts ({m} high risk) — tap for the summary":
        "השבוע: {n} התראות ({m} בסיכון גבוה) — אפשר להקיש לסיכום",
    "{name}: 1 alert": "{name}: התראה אחת",
    "{name}: {n} alerts": "{name}: {n} התראות",
    "{n} during school hours": "{n} בשעות בית הספר",
    "{n} after 22:00": "{n} אחרי 22:00",
    "While notifications were paused: 1 alert": "בזמן שההתראות היו מושהות: התראה אחת",
    "While notifications were paused: {n} alerts": "בזמן שההתראות היו מושהות: {n} התראות",
    "Protection may be off": "ייתכן שההגנה כבויה",
    "Notification access was turned off on {name}'s phone, so messages are not being checked.":
        "הגישה להתראות כובתה בטלפון של {name}, ולכן ההודעות לא נבדקות.",
    "{name}'s phone has not checked in for over a day. It may be off, offline, or the app was removed.":
        "הטלפון של {name} לא דיווח כבר יותר מיממה. ייתכן שהוא כבוי, לא מחובר לאינטרנט, או שהאפליקציה הוסרה.",

    # ── explain this alert ───────────────────────────────────────────────────
    "Name-calling or mocking: words meant to put your child down.":
        "קללות, כינויים או לעג: מילים שנועדו להשפיל את הילד/ה שלכם.",
    "Leaving your child out on purpose, e.g. 'nobody wants you here' or removing them from a group.":
        "הוצאה מכוונת של הילד/ה מהחבורה, למשל 'אף אחד לא רוצה אותך פה' או הסרה מקבוצה.",
    "A threat of harm, now or later, to your child or someone close to them.":
        "איום בפגיעה, עכשיו או בהמשך, בילד/ה שלכם או במישהו קרוב.",
    "Sexual comments, requests or pressure. This is never OK toward a child.":
        "הערות, בקשות או לחץ בעלי אופי מיני. זה אף פעם לא בסדר כלפי ילד/ה.",
    "Pressure toward self-harm, e.g. telling your child to hurt themselves.":
        "לחץ לפגיעה עצמית, למשל לומר לילד/ה שלכם לפגוע בעצמו/ה.",
    "Attacks on who your child is: religion, origin, gender, disability, looks.":
        "התקפות על מי שהילד/ה שלכם: דת, מוצא, מגדר, מוגבלות, מראה.",
    "A message the older model scored as bullying (it does not tell the kind).":
        "הודעה שהמודל הקודם סיווג כבריונות (הוא לא מבחין בסוג).",
    "A category of harmful content.": "סוג של תוכן פוגעני.",
    "Ask your child how the conversation made them feel, without judging. One insult among friends can be banter; a pattern is not.":
        "שאלו את הילד/ה איך הרגיש/ה בשיחה, בלי לשפוט. עלבון אחד בין חברים יכול להיות צחוק; דפוס חוזר הוא לא.",
    "Being left out hurts as much as insults. Ask about the group and whether this keeps happening.":
        "להישאר מחוץ לחבורה כואב לא פחות מעלבונות. שאלו על הקבוצה והאם זה חוזר על עצמו.",
    "Talk to your child today. If the threat is specific (a place, a time, a weapon), contact the school or the police.":
        "דברו עם הילד/ה עוד היום. אם האיום ספציפי (מקום, זמן, נשק), פנו לבית הספר או למשטרה (100).",
    "Reassure your child they did nothing wrong. Keep evidence (screenshots), block the sender, and report it to the platform; if an adult is involved, contact the police.":
        "הבהירו לילד/ה שאין עליו/ה שום אשמה. שמרו ראיות (צילומי מסך), חסמו את השולח ודווחו לפלטפורמה; אם מעורב אדם מבוגר, פנו למשטרה (100) או למוקד 105.",
    "Check in with your child now and calmly. If you are worried about their safety, contact a professional or emergency services.":
        "בדקו מה שלום הילד/ה עכשיו, ברוגע. אם אתם דואגים לשלומו/ה, פנו לאיש/אשת מקצוע, לער״ן 1201 או לשירותי החירום (מד״א 101).",
    "Let your child know the problem is the sender, not them. Report the account to the platform and, if it is a classmate, to the school.":
        "הבהירו לילד/ה שהבעיה היא במי ששלח, לא בו/ה. דווחו על החשבון לפלטפורמה, ואם מדובר בתלמיד/ה מהכיתה, גם לבית הספר.",
    "Ask your child about the conversation and whether it keeps happening.":
        "שאלו את הילד/ה על השיחה והאם זה חוזר על עצמו.",
    "This is an automatic assessment from a single message notification. It can be wrong, and it does not see the whole conversation. If it is a false alarm, mark it so: that helps improve the model.":
        "זו הערכה אוטומטית שמבוססת על התראה של הודעה אחת. היא יכולה לטעות, והיא לא רואה את כל השיחה. אם זו התראת שווא, סמנו אותה כך: זה עוזר לשפר את המודל.",
    "flagged": "סומן",
    "very likely": "סביר מאוד",
    "likely": "סביר",
    "possible": "אפשרי",
    "High risk": "סיכון גבוה",
    "Medium risk": "סיכון בינוני",
    "Low risk": "סיכון נמוך",
    "The message was borderline: you see it because sensitivity is set to 'high' for this category. It did not send a notification.":
        "ההודעה הייתה על הגבול: היא מוצגת לכם כי הרגישות לקטגוריה הזו מוגדרת 'גבוהה'. לא נשלחה עליה התראה.",
    "'{category}' is always treated as high risk.": "קטגוריית '{category}' נחשבת תמיד לסיכון גבוה.",
    "Insults, exclusion and hate speech start as medium risk.": "עלבונות, הדרה ודברי שנאה מתחילים כסיכון בינוני.",
    "The same sender sent several harmful messages to your child within 24 hours, so the risk was raised.":
        "מאותו מקור נשלחו לילד/ה שלכם כמה הודעות פוגעניות בתוך 24 שעות, ולכן רמת הסיכון הועלתה.",
    "High-risk alerts are always sent to you straight away, even during quiet hours.":
        "התראות בסיכון גבוה נשלחות אליכם תמיד מיד, גם בשעות השקט.",
    "a messaging app": "אפליקציית הודעות",
    "A message from {sender} on {app} looks like {category} ({confidence}).":
        "הודעה מ-{sender} ב-{app} נראית כמו {category} ({confidence}).",
    "A message on {app} looks like {category} ({confidence}).": "הודעה ב-{app} נראית כמו {category} ({confidence}).",
    "Because this sender keeps going, consider blocking them and keeping screenshots.":
        "מכיוון שההודעות מאותו מקור ממשיכות, כדאי לשקול חסימה ולשמור צילומי מסך.",

    # ── conversation coach ───────────────────────────────────────────────────
    "Keep it short, warm and concrete. Younger children answer better to simple questions while doing something together (drawing, a walk, the car).":
        "קצר, חם ומוחשי. ילדים צעירים עונים טוב יותר לשאלות פשוטות תוך כדי פעילות משותפת (ציור, הליכה, נסיעה באוטו).",
    "Be curious, not alarmed. Pre-teens worry about losing the phone or being embarrassed in front of friends, so say early that they are not in trouble.":
        "סקרנות, לא בהלה. בגיל הזה חוששים לאבד את הטלפון או להתבייש מול חברים, אז כדאי להבהיר כבר בהתחלה שאין כאן עונש.",
    "Treat them as a partner. Teens want control over what happens next: ask what they think should happen before suggesting anything.":
        "התייחסו אליהם כשותפים. בני ובנות נוער רוצים שליטה על מה שיקרה הלאה: שאלו מה לדעתם צריך לקרות לפני שאתם מציעים משהו.",
    "Take a breath first. If you are angry or scared, wait until you are calm: your child reads your face before your words.":
        "קודם כול, לנשום. אם אתם כועסים או מפוחדים, חכו עד שתירגעו: הילד/ה קורא/ת את הפנים שלכם לפני המילים.",
    "Pick a private, unhurried moment. Side by side (a drive, cooking) often works better than face to face.":
        "בחרו רגע פרטי ולא לחוץ. זה לצד זה (בנסיעה, בבישול) עובד לרוב טוב יותר מפנים מול פנים.",
    "Do not open by showing the phone or quoting the message. Start with how they are.":
        "אל תפתחו בהצגת הטלפון או בציטוט ההודעה. התחילו בשאלה איך הילד/ה מרגיש/ה.",
    "Taking the phone away as a reaction. Children stop telling adults when they fear that.":
        "לקחת את הטלפון כתגובה. ילדים מפסיקים לספר למבוגרים כשהם חוששים מזה.",
    "\"Why didn't you tell me?\" It sounds like blame, even when you mean worry.":
        "\"למה לא סיפרת לי?\" זה נשמע כמו האשמה, גם כשהכוונה היא דאגה.",
    "Contacting the other child or their parents yourself before talking it over with your child.":
        "לפנות בעצמכם לילד/ה האחר/ת או להורים שלו/ה לפני שדיברתם על זה עם הילד/ה שלכם.",
    "Promising to keep a secret you may not be able to keep (for example a threat or self-harm).":
        "להבטיח לשמור סוד שאולי לא תוכלו לשמור (למשל איום או פגיעה עצמית).",
    "That is OK. Say you are there whenever they want, and mean it: \"My door is open, no questions, no punishment.\"":
        "זה בסדר. אמרו שאתם כאן מתי שרק ירצו, ותתכוונו לזה: \"הדלת שלי פתוחה, בלי שאלות ובלי עונשים.\"",
    "Try again in a day or two, in a different setting. Short check-ins often work better than one big talk.":
        "נסו שוב בעוד יום-יומיים, במקום אחר. שיחות קצרות עובדות לרוב טוב יותר משיחה אחת גדולה.",
    "Offer another trusted adult (an aunt, a coach, the school counselor) if talking to you feels hard.":
        "הציעו מבוגר/ת אחר/ת שסומכים עליו/ה (דודה, מאמן/ת, היועץ/ת בבית הספר) אם קשה לדבר דווקא איתכם.",
    "This sender keeps going. Blocking them and keeping screenshots is reasonable even if your child says it is fine.":
        "ההודעות מאותו מקור ממשיכות. חסימה ושמירת צילומי מסך הן צעד סביר, גם אם הילד/ה אומר/ת שהכול בסדר.",
    "Generated on our server from the alert's category only. The message is not quoted and nothing is sent to any other service.":
        "נוצר בשרת שלנו רק לפי הקטגוריה של ההתראה. ההודעה לא מצוטטת ושום דבר לא נשלח לשירות אחר.",
    "Talk today, in person. Asking directly about self-harm does not put the idea in their head; it shows them they can tell you. If you think they are in danger, call emergency services.":
        "כדאי לדבר היום, פנים אל פנים. שאלה ישירה על פגיעה עצמית לא מכניסה את הרעיון לראש; היא מראה לילד/ה שאפשר לספר לכם. אם נראה לכם שיש סכנה, התקשרו לשירותי החירום (מד״א 101, משטרה 100).",
    "Talk today. Keep evidence before anything is deleted, and do not hesitate to involve the police: this is what they are there for.":
        "כדאי לדבר היום. שמרו ראיות לפני שמשהו נמחק, ואל תהססו לערב את המשטרה (100): בשביל זה היא קיימת.",
    "This was rated high risk. Try to talk today rather than waiting for the weekend.":
        "ההתראה דורגה בסיכון גבוה. כדאי לנסות לדבר היום ולא לחכות לסוף השבוע.",
    "that app": "האפליקציה הזו",
    # openers (what the guardian can say to the child)
    "Has anyone been saying mean things to you lately?": "מישהו אמר לך דברים מרושעים לאחרונה?",
    "Some kids say unkind stuff online. Has that happened to you?": "יש ילדים שאומרים דברים לא נחמדים ברשת. זה קרה גם לך?",
    "How are things in your chats lately? Anyone being a pain?": "מה קורה בצ'אטים שלך לאחרונה? מישהו מציק?",
    "I've heard {app} can get pretty harsh. Is it ever like that for you?":
        "שמעתי שב-{app} זה יכול להיות די קשוח. זה ככה גם אצלך לפעמים?",
    "How are things with people online lately? You can be honest, I won't freak out.":
        "איך הולך עם אנשים ברשת לאחרונה? אפשר לספר לי בכנות, אני לא אתחרפן.",
    "Is there anything going on in {app} you'd want a second opinion on?":
        "קורה משהו ב-{app} שהיית רוצה לשמוע עליו דעה נוספת?",
    "Who did you play with today? Was anyone left out?": "עם מי שיחקת היום? מישהו נשאר בחוץ?",
    "Do you ever feel left out by your friends?": "יוצא לך להרגיש שהחברים משאירים אותך בחוץ?",
    "How's your friend group these days? Things okay in the group chats?":
        "מה המצב עם החברים בזמן האחרון? הכול בסדר בקבוצות?",
    "Being left out of a group is really hard. Has anything like that happened?":
        "להישאר מחוץ לקבוצה זה ממש קשה. קרה משהו כזה?",
    "You seem a bit off lately. Is something going on with your friends?":
        "נראה לי שמשהו קצת לא בסדר לאחרונה. קורה משהו עם החברים?",
    "Friend groups shift a lot at your age. How is yours?": "חבורות משתנות הרבה בגיל שלך. איך אצלך?",
    "Has anyone said they would hurt you or someone you love?": "מישהו אמר שיפגע בך או במישהו שיקר לך?",
    "If someone ever scared you online, you can always tell me. Has that happened?":
        "אם מישהו אי פעם הפחיד אותך ברשת, תמיד אפשר לספר לי. זה קרה?",
    "I want to check something important with you: has anyone threatened you, online or at school?":
        "אני רוצה לבדוק איתך משהו חשוב: מישהו איים עליך, ברשת או בבית הספר?",
    "If someone said something scary to you, I'd want to help, not punish. Has that happened?":
        "אם מישהו אמר לך משהו מפחיד, הייתי רוצה לעזור, לא להעניש. זה קרה?",
    "I need to ask you straight, because I care: has anyone threatened you?":
        "אני רוצה לשאול אותך ישירות, כי אכפת לי: מישהו איים עליך?",
    "Is anyone making you feel unsafe, online or off it?": "מישהו גורם לך להרגיש לא בטוח/ה, ברשת או מחוצה לה?",
    "Has anyone online asked you for pictures or said things about your body?":
        "מישהו ברשת ביקש ממך תמונות או אמר דברים על הגוף שלך?",
    "Remember our rule: no secrets about touching or pictures. Has anyone asked you to keep one?":
        "זוכר/ת את הכלל שלנו: אין סודות לגבי נגיעות או תמונות. מישהו ביקש ממך לשמור סוד כזה?",
    "Has anyone online sent you something sexual or asked you for photos?":
        "מישהו ברשת שלח לך משהו מיני או ביקש ממך תמונות?",
    "If someone pressures you for pictures, it is never your fault. Has that happened?":
        "אם מישהו לוחץ עליך לשלוח תמונות, זו אף פעם לא אשמתך. זה קרה?",
    "Has anyone been pressuring you for pics or saying sexual stuff you didn't want?":
        "מישהו לחץ עליך לשלוח תמונות או אמר לך דברים מיניים שלא רצית?",
    "Whatever happened, you're not in trouble. Has someone been crossing a line with you?":
        "לא משנה מה קרה, אף אחד לא כועס עליך. מישהו חצה איתך גבול?",
    "Has anyone told you to hurt yourself?": "מישהו אמר לך לפגוע בעצמך?",
    "How are you feeling inside lately? Sad, worried, angry?": "איך ההרגשה שלך בפנים לאחרונה? עצב, דאגה, כעס?",
    "Has anyone said something to you about hurting yourself?": "מישהו אמר לך משהו על לפגוע בעצמך?",
    "Sometimes people feel so low they think about hurting themselves. Have you ever felt that way?":
        "לפעמים אנשים מרגישים כל כך רע שהם חושבים לפגוע בעצמם. הרגשת פעם ככה?",
    "I want to ask you directly, because it matters: have you been thinking about hurting yourself?":
        "אני רוצה לשאול אותך ישירות, כי זה חשוב: חשבת לפגוע בעצמך?",
    "Has anyone been telling you to hurt yourself or that people would be better off without you?":
        "מישהו אמר לך לפגוע בעצמך, או שלאנשים יהיה טוב יותר בלעדיך?",
    "Has anyone made fun of you for who you are or where our family comes from?":
        "מישהו צחק עליך בגלל מי שאת/ה או בגלל המקום שהמשפחה שלנו באה ממנו?",
    "Some people say hurtful things about how others look or pray. Has that happened to you?":
        "יש אנשים שאומרים דברים פוגעים על איך שאחרים נראים או מתפללים. זה קרה לך?",
    "Has anyone been attacking you for who you are? That is never okay.":
        "מישהו תוקף אותך בגלל מי שאת/ה? זה אף פעם לא בסדר.",
    "Have you seen hateful stuff aimed at you or your friends lately?":
        "ראית לאחרונה תכנים של שנאה שמכוונים אליך או אל החברים שלך?",
    "Has anyone been coming at you for who you are? I'm on your side, whatever it is.":
        "מישהו מתנפל עליך בגלל מי שאת/ה? אני בצד שלך, לא משנה מה.",
    "Hate online can really wear you down. Is any of it aimed at you?":
        "שנאה ברשת יכולה ממש לשחוק. משהו ממנה מכוון אליך?",
    "Is anyone being unkind to you online?": "מישהו לא נחמד אליך ברשת?",
    "How are things in your chats lately?": "מה קורה בצ'אטים שלך לאחרונה?",
    "Anything going on online you'd want to talk through?": "קורה משהו ברשת שהיית רוצה לדבר עליו?",
    # what to listen for
    "Whether it is one moment of banter or a pattern from the same people.":
        "האם זה רגע אחד של צחוקים או דפוס שחוזר מאותם אנשים.",
    "Whether it is spreading (screenshots, other kids joining in).":
        "האם זה מתפשט (צילומי מסך, ילדים נוספים שמצטרפים).",
    "Whether a whole group is involved and whether it continues at school.":
        "האם מעורבת קבוצה שלמה והאם זה ממשיך גם בבית הספר.",
    "Changes in sleep, appetite or wanting to go to school.": "שינויים בשינה, בתיאבון או ברצון ללכת לבית הספר.",
    "Specifics: a time, a place, a weapon, or knowledge of where your child lives or studies.":
        "פרטים: שעה, מקום, נשק, או ידיעה איפה הילד/ה שלכם גר/ה או לומד/ת.",
    "Whether the person is someone they know in real life.": "האם מדובר במישהו שהילד/ה מכיר/ה גם מחוץ לרשת.",
    "Whether the sender is an adult or a stranger, and whether images were already shared.":
        "האם השולח הוא אדם מבוגר או זר, והאם כבר נשלחו תמונות.",
    "Threats to share images (sextortion): this is a crime and not your child's fault.":
        "איומים להפיץ תמונות (סחטנות מינית): זו עבירה פלילית, וזו לא אשמת הילד/ה.",
    "Any plan, means or timing. Take every mention seriously.": "כל תוכנית, אמצעי או תזמון. התייחסו ברצינות לכל אזכור.",
    "Hopeless language: \"no point\", \"better without me\".": "שפה של חוסר תקווה: \"אין טעם\", \"יהיה טוב יותר בלעדיי\".",
    "Whether it comes from classmates (the school must act) or strangers (report and block).":
        "האם זה מגיע מילדים בכיתה (בית הספר חייב לפעול) או מזרים (לדווח ולחסום).",
    "Whether your child is starting to believe it.": "האם הילד/ה מתחיל/ה להאמין לזה.",
    "Who is involved and whether it keeps happening.": "מי מעורב והאם זה חוזר על עצמו.",
    # next steps
    "Agree together: ignore, mute, block or report. Let your child choose where possible.":
        "החליטו יחד: להתעלם, להשתיק, לחסום או לדווח. כשאפשר, תנו לילד/ה לבחור.",
    "If it keeps happening, take screenshots before blocking.": "אם זה חוזר, צלמו מסך לפני החסימה.",
    "Help your child find one friendly person to lean on, online or offline.":
        "עזרו לילד/ה למצוא חבר/ה אחד/ת שאפשר להישען עליו/ה, ברשת או מחוצה לה.",
    "If classmates are involved, a calm message to the homeroom teacher can help.":
        "אם מעורבים ילדים מהכיתה, הודעה רגועה למחנך/ת יכולה לעזור.",
    "Save evidence (screenshots with names and dates) before anything is deleted.":
        "שמרו ראיות (צילומי מסך עם שמות ותאריכים) לפני שמשהו נמחק.",
    "If the threat is specific or your child is scared, contact the school and the police today.":
        "אם האיום ספציפי או שהילד/ה מפחד/ת, פנו עוד היום לבית הספר ולמשטרה (100).",
    "Save evidence, block the sender and report the account to the platform.":
        "שמרו ראיות, חסמו את השולח ודווחו על החשבון לפלטפורמה.",
    "If an adult is involved or images are being used as a threat, contact the police. Do not forward the images to anyone, including yourself.":
        "אם מעורב אדם מבוגר או שמשתמשים בתמונות כאיום, פנו למשטרה (100) או למוקד 105. אל תעבירו את התמונות לאף אחד, גם לא לעצמכם.",
    "Stay with your child and remove easy access to means of self-harm.":
        "הישארו עם הילד/ה והרחיקו גישה קלה לאמצעים לפגיעה עצמית.",
    "Get professional help today: your family doctor, a mental-health hotline or emergency services.":
        "קבלו עזרה מקצועית עוד היום: רופא/ת המשפחה, ער״ן 1201 או שירותי החירום (מד״א 101).",
    "Report the account to the platform; if it is a classmate, tell the school in writing.":
        "דווחו על החשבון לפלטפורמה; אם מדובר בילד/ה מהכיתה, עדכנו את בית הספר בכתב.",
    "Remind your child that the problem is the sender's views, not who they are.":
        "הזכירו לילד/ה שהבעיה היא בדעות של מי ששלח, לא במי שהילד/ה.",
    "Agree on a next step together: block, report or tell a teacher.":
        "החליטו יחד על הצעד הבא: לחסום, לדווח או לספר למורה.",
    # help resources
    "ERAN emotional first aid": "ער״ן - עזרה ראשונה נפשית",
    "Your child (or you) needs someone to talk to, any time.": "הילד/ה (או אתם) צריכים מישהו לדבר איתו, בכל שעה.",
    "National Child Online Protection Center": "המוקד הלאומי להגנה על ילדים ברשת",
    "Online harm to a child: bullying, sextortion, threats.": "פגיעה ברשת בילד/ה: בריונות, סחטנות מינית, איומים.",
    "Police": "משטרה",
    "Immediate danger.": "סכנה מיידית.",
    "Local emergency number": "מספר החירום המקומי",
    "Immediate danger, outside Israel.": "סכנה מיידית, מחוץ לישראל.",

    # ── weekly wellbeing report ──────────────────────────────────────────────
    "this week": "השבוע",
    "in the last {days} days": "ב-{days} הימים האחרונים",
    "No harmful messages were detected for {name} {period}.": "לא זוהו הודעות פוגעניות אצל {name} {period}.",
    "{name} received 1 flagged message {period}.": "{name} קיבל/ה הודעה אחת שסומנה {period}.",
    "{name} received 1 flagged message {period}, mostly {cats}.":
        "{name} קיבל/ה הודעה אחת שסומנה {period}, בעיקר {cats}.",
    "{name} received {n} flagged messages {period}.": "{name} קיבל/ה {n} הודעות שסומנו {period}.",
    "{name} received {n} flagged messages {period}, mostly {cats}.":
        "{name} קיבל/ה {n} הודעות שסומנו {period}, בעיקר {cats}.",
    "1 was high risk (threats, sexual content, self-harm pressure or a sender who kept going).":
        "אחת מהן הייתה בסיכון גבוה (איומים, תוכן מיני, לחץ לפגיעה עצמית או מקור שלא הפסיק).",
    "{n} were high risk (threats, sexual content, self-harm pressure or a sender who kept going).":
        "{n} מהן היו בסיכון גבוה (איומים, תוכן מיני, לחץ לפגיעה עצמית או מקור שלא הפסיק).",
    "That is more than the period before ({n}).": "זה יותר מבתקופה הקודמת ({n}).",
    "That is fewer than the period before ({n}). A good sign.": "זה פחות מבתקופה הקודמת ({n}). סימן טוב.",
    "1 sender sent several harmful messages: worth a calm conversation.":
        "גורם אחד שלח כמה הודעות פוגעניות: כדאי לשוחח על זה בנחת.",
    "{n} senders sent several harmful messages: worth a calm conversation.":
        "{n} גורמים שלחו כמה הודעות פוגעניות: כדאי לשוחח על זה בנחת.",
    "{name} asked for help 1 time.": "{name} ביקש/ה עזרה פעם אחת.",
    "{name} asked for help {n} times.": "{name} ביקש/ה עזרה {n} פעמים.",
    "{name} answered {answered} of {sent} check-ins.": "{name} ענה/תה על {answered} מתוך {sent} הודעות \"מה שלומך\".",
    "You marked {n} as a false alarm; that feedback helps improve the model.":
        "סימנתם {n} כהתראת שווא; המשוב הזה עוזר לשפר את המודל.",

    # ── risk insights ────────────────────────────────────────────────────────
    "late at night (00:00-06:00)": "מאוחר בלילה (00:00-06:00)",
    "in the morning (06:00-12:00)": "בבוקר (06:00-12:00)",
    "during school hours": "בשעות בית הספר",
    "in the afternoon (12:00-18:00)": "אחר הצהריים (12:00-18:00)",
    "in the evening (18:00-22:00)": "בערב (18:00-22:00)",
    "after 22:00": "אחרי 22:00",
    "Unknown app": "אפליקציה לא ידועה",
    "No harmful messages in this period. Nothing to see here, which is good news.":
        "לא היו הודעות פוגעניות בתקופה הזו. אין כאן מה לראות, וזו בשורה טובה.",
    "Only 1 alert in this period: not enough to see a pattern.": "רק התראה אחת בתקופה הזו: זה לא מספיק כדי לזהות דפוס.",
    "Only {n} alerts in this period: not enough to see a pattern.":
        "רק {n} התראות בתקופה הזו: זה לא מספיק כדי לזהות דפוס.",
    "Most alerts come from {app} ({share}%).": "רוב ההתראות מגיעות מ-{app} ({share}%).",
    "Most alerts come from {app}, mostly {band} ({share}%).": "רוב ההתראות מגיעות מ-{app}, בעיקר {band} ({share}%).",
    "All alerts come from {app} ({share}%).": "כל ההתראות מגיעות מ-{app} ({share}%).",
    "All alerts come from {app}, mostly {band} ({share}%).": "כל ההתראות מגיעות מ-{app}, בעיקר {band} ({share}%).",
    "Alerts are spread across apps ({names}); no single app stands out.":
        "ההתראות מתפזרות בין כמה אפליקציות ({names}); אף אחת לא בולטת במיוחד.",
    "{pct}% arrive after 22:00 or overnight, when a child is often alone with the phone. A phone-free bedtime can help.":
        "{pct}% מגיעות אחרי 22:00 או בלילה, כשילדים נמצאים לרוב לבד עם הטלפון. שעת שינה בלי טלפון יכולה לעזור.",
    "{pct}% arrive during school hours: the school may want to know, especially if it involves classmates.":
        "{pct}% מגיעות בשעות בית הספר: ייתכן שבית הספר ירצה לדעת, במיוחד אם מעורבים ילדים מהכיתה.",
    "The most serious alerts come from {app} ({n} high risk).": "ההתראות החמורות ביותר מגיעות מ-{app} ({n} בסיכון גבוה).",
    "Weekends (Friday-Saturday) are noticeably busier than school days.":
        "בסופי שבוע (שישי-שבת) יש הרבה יותר התראות מאשר בימי לימודים.",

    # ── protection health, devices, audit ────────────────────────────────────
    "The phone has not reported yet.": "הטלפון עדיין לא דיווח.",
    "Notification access is turned off on the phone, so messages cannot be checked.":
        "הגישה להתראות כבויה בטלפון, ולכן אי אפשר לבדוק הודעות.",
    "The phone has not checked in for {hours} hours (switched off, no internet, or the app was removed).":
        "הטלפון לא דיווח כבר {hours} שעות (כבוי, בלי אינטרנט, או שהאפליקציה הוסרה).",
    "Android paused the message listener on the phone. Opening the app on the phone usually restarts it.":
        "אנדרואיד השהה את קליטת ההודעות בטלפון. פתיחת האפליקציה בטלפון מפעילה אותה מחדש בדרך כלל.",
    "Battery optimisation is on: protection may be delayed when the phone rests.":
        "חיסכון הסוללה פעיל: ההגנה עלולה להתעכב כשהטלפון במנוחה.",
    "{n} messages are waiting for internet on the phone.": "{n} הודעות ממתינות בטלפון לחיבור לאינטרנט.",
    "This phone (older app)": "הטלפון הזה (גרסה ישנה של האפליקציה)",
    "Phone": "טלפון",
    "Deleted user": "משתמש שנמחק",
    "Unknown": "לא ידוע",
}
