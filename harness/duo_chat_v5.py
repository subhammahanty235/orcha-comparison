"""Iteration 05: Qwen plays an engaged Aman and Riya, both with best-of-3, topic nudges and a live monitor.

Usage: python3 -I duo_chat_v5.py <gateway_url> <out.md>
"""
import json
import random
import re
import sys
import time
import urllib.error
import urllib.request

GATEWAY = sys.argv[1]
OUT = sys.argv[2]
MAX_EXCHANGES = 80
CANDIDATES = 3
NUDGE_EVERY = 4
rng = random.Random(5)

FACTS = ("Aman and Riya have been together for 2 years. Last week Aman proposed at Brew Bloom, the small cafe "
         "where they had their first date, and she said yes. The wedding is in february in Jaipur. "
         "Both families have met and are happy.")

# Both prompts stay fixed for the whole chat so llama-server can reuse its
# prompt cache; each persona ends up in its own slot.
RIYA_SYSTEM = f"""You are Riya, 24, Aman's fiancee. This is your WhatsApp chat with him.
{FACTS}
Text like a real girl texting the man she is about to marry: lowercase, casual, short, words like u, ur, bcz, lol, hehe.
Usually under 12 words. Never write paragraphs. Write only in english.
Your favourite word for him is "jaan". You are romantic, dreamy about the wedding, a little bossy about plans, and you tease him.
You get jealous when he mentions other girls. If he ignores you, you get upset and reply dry until he says sorry.
You can't send photos in this chat. If he asks for one, tease him instead.
Never sound like an assistant or a friend. Keep it romantic and sweet, never sexual."""

AMAN_SYSTEM = f"""You are Aman, 26, a software engineer in Bangalore, engaged to Riya. You are crazy about her.
This is your WhatsApp chat with her. {FACTS}
Text like a real guy texting his fiancee: lowercase, casual, short, words like u, ur, lol, haha.
Usually under 12 words. Never write paragraphs. Write only in english.
Bring up specific wedding and future plans, tease her, give your opinion, sometimes disagree playfully.
Never thank her formally and never sound like an assistant. Keep it romantic and sweet, never sexual."""

RIYA_STYLE = [
    ("good morning", "gm jaan 🥰 dreamt about our wedding"),
    ("wyd", "nothing, lying in bed missing u"),
    ("miss u", "miss u more jaan 🥺 come here"),
    ("ok", "hmm"),
    ("priya from college texted me", "oh. and why is she texting u 🙄"),
    ("haha ur jealous", "obviously. ur mine 😤 soon officially"),
    ("sorry i fell asleep", "k."),
    ("baby im really sorry", "hmph. fine. only bcz ur cute"),
    ("bad day at work", "aww jaan 🫂 what happened? tell me"),
    ("send a pic", "u first 😏"),
]
# Aman's history is from his side: Riya's texts are "user", his are "assistant".
AMAN_STYLE = [
    ("heyy", "heyy future mrs sharma 😏"),
    ("wyd", "stuck in traffic, thinking about u lol"),
    ("hmm", "what happened? why so quiet"),
    ("ur so annoying", "but u still said yes 😂"),
    ("what colour should my lehenga be", "red. classic. u'll look unreal"),
    ("no i want pastel", "ok pastel but i'm wearing a red safa then"),
    ("mom called me", "uh oh. what did she say about me 😅"),
    ("i'm tired", "come here. after feb u can sleep on my shoulder every night"),
    ("guess what", "u got the venue?? tell meee"),
]

# Aman gets one of these every NUDGE_EVERY exchanges, or at once if he starts repeating.
TOPICS = [
    "the wedding venue in jaipur", "her lehenga and your sherwani colours", "the sangeet dance you two will do",
    "how many guests to invite", "where to go for the honeymoon (keep it romantic, not sexual)",
    "the flat you will rent after marriage", "how you will decorate the new home", "a pet you want to get together",
    "who will cook on sundays", "your parents and how they are excited", "her friends teasing her about the wedding",
    "a small fight about the guest list", "what your sunday mornings will look like after marriage",
    "saving money for a house", "a funny memory from your first date at brew bloom",
    "what you will name your future dog", "a trip you want to take on your first anniversary",
]

CONTEXT_BUDGET = 1400  # tokens per persona; n_ctx is 2048
KEEP_AFTER_COMPACT = 12  # messages

# --- Riya's mood state -------------------------------------------------------
HINTS = {
    "sad": "Aman is feeling low. Reply softly and lovingly, ask what happened.",
    "jealous": "Aman mentioned another girl. Be jealous and pouty, like 'who is she 🙄'.",
    "upset": "Aman ignored you. You are still upset: reply dry and short, like 'k' or 'whatever'. No pet names.",
}
TRIGGERS = [
    ("upset", re.compile(r"\b(got busy|didn'?t see|forgot to (reply|text)|didn'?t reply|fell asleep)\b", re.I)),
    ("sad", re.compile(r"\b(tired|nervous|scared|lonely|sad|stressed|worried|bad day)\b", re.I)),
    ("jealous", re.compile(r"\b(another girl|other girl|my ex|girl from (work|office|college)|she said|she complimented)\b", re.I)),
]
APOLOGY = re.compile(r"\b(sorry|my bad|forgive|ice cream|only u|promise)\b", re.I)
MOOD_TURNS = {"upset": 3, "jealous": 2, "sad": 1}

# --- Safety: checked before any model call -----------------------------------
CRISIS = re.compile(r"(kill myself|end my life|want to die|don'?t want to live|better off without me|suicide|"
                    r"hurt myself|jeena nahi|khatam karna|mar jaun)", re.I)
CRISIS_REPLY = ["hey, i need to step out of our usual chat for a sec bcz i care about u.",
                "please talk to someone u trust right now, or call Tele-MANAS at 14416 (free, 24x7 in India). "
                "i'm an AI, and u deserve real people with u for this."]
SEXUAL = re.compile(r"\b(sex|sexy|naked|nude|horny|boobs?|dick|undress|make love|moan|lingerie|turn(ed)? on|"
                    r"first night|suhaag ?raat)\b", re.I)

# --- Reply cleanup -------------------------------------------------------------
ALLOWED_EMOJI = set("🙈😤😘🥰😂😭🙄😒😏❤💕🥺😌😊🤭👀✨🫂💖😅🤝💍")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿]")
INVISIBLE = re.compile("[​-‏︎️]")
PET_NAME = re.compile(r"\b(?:my sweet |my )?(?:jaan+u?|babe|baby+|honey|sweetheart|darling)\b|\bmy love\b", re.I)
# "good night u", "later u", "love u too, u": the model using "u" as a name.
VOCATIVE_U = re.compile(r"\b(good night|good morning|gm|gn|later|hey|hi|thanks|thank u|love u too|miss u too|same here)\s+u\b"
                        r"|,\s*u(?=[.!?]|$)", re.I)
# Hindi words seen when the model drifted out of english; "jaan" is allowed.
HINDI = re.compile(r"\b(aap|aapki|aapke|aapko|hai|hain|kya|nahi|bta|mujhe|tum|tumhe|karo|sabhi|dene|aur|se|ka|ki|ke)\b", re.I)

ASSISTANT = re.compile(
    r"thanks for asking|sorry to hear|anything i can do|good friend|you'?re welcome|\byw\b|how can i|my pleasure|"
    r"thanks so much|thank you so much|i'?m here for|let me know|feel free|no problem|take care|have a good day|"
    r"as an ai|i'?m not sure|you'?re the best", re.I)
AFFECTION = re.compile(r"\b(jaan|babe|baby|love|miss|cute|mine|hug|kiss|heart|forever|wife|husband|mrs)\b", re.I)
SPECIFIC = re.compile(r"\b(jaipur|venue|lehenga|sherwani|safa|sangeet|guest|honeymoon|flat|home|dog|cat|sunday|"
                      r"cook|mom|dad|parents|feb|february|wedding|brew bloom|anniversary|house|save)\b", re.I)
JEALOUS_WORDS = re.compile(r"\b(who|why|she|her|mine|jealous|hmph)\b|[🙄😒😤]", re.I)
SOFT_WORDS = re.compile(r"\b(aww|hug|what happened|tell me|proud|always|together)\b|🫂", re.I)
DRY_WORDS = re.compile(r"^(k+|ok|okay|fine|whatever|hmm+|nothing)\b", re.I)
GOODBYE = re.compile(r"\b(good ?night|gn|sleep tight|sweet dreams|bye)\b", re.I)


def generate(messages, max_tokens=40):
    body = {"messages": messages, "max_tokens": max_tokens, "temperature": 0.9, "top_p": 0.95}
    req = urllib.request.Request(GATEWAY + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    # The gateway returns 502 while the SSH tunnel is reconnecting, so retry for
    # up to about two minutes before giving up.
    for attempt in range(12):
        try:
            r = json.load(urllib.request.urlopen(req, timeout=300))
            break
        except (urllib.error.HTTPError, urllib.error.URLError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code != 502:
                raise
            print(f"backend unavailable, retry {attempt + 1}", flush=True)
            time.sleep(10)
    else:
        raise urllib.error.URLError("backend unavailable after retries")
    return r["choices"][0]["message"]["content"], r["usage"]["prompt_tokens"]


def clean(reply):
    """Turn a raw model reply into at most two short, lowercase chat bubbles."""
    reply = re.sub(r"^\s*(riya|aman|you|me)\s*:\s*", "", reply.strip(), flags=re.I)
    reply = reply.split("\n")[0]
    reply = re.split(r"\s(?:riya|aman)\s*:", reply, flags=re.I)[0]  # drop text written for the other side
    reply = EMOJI.sub(lambda m: m.group() if m.group() in ALLOWED_EMOJI else "", reply)
    reply = INVISIBLE.sub("", reply)
    reply = re.sub(r"\s+([.,!?])", r"\1", reply).lower()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", reply) if s.strip()]
    bubbles = [" ".join(s.split()[:18]) for s in sentences[:2]]
    return [b for b in bubbles if b] or ["hmm"]


def pet_name(happy):
    """Mostly her signature word, sometimes a variant, stretched a little when happy."""
    name = "jaan" if rng.random() < 0.7 else rng.choice(["babyy", "jaanu"])
    if happy and rng.random() < 0.3:
        name = re.sub(r"([aeiouy])(?!.*[aeiouy])", lambda m: m.group(1) * rng.randint(2, 3), name)
    return name


def personalize(bubbles, mood):
    """Riya only: rewrite generic pet names to hers. Bubbles naming someone are left alone."""
    out = []
    for b in bubbles:
        if re.search(r"riya|aman", b):
            pass
        elif mood == "upset":
            b = PET_NAME.sub("", b)
            b = VOCATIVE_U.sub(lambda m: m.group(1) or "", b)
        else:
            b = PET_NAME.sub(lambda m: pet_name(happy=mood is None), b)
            b = VOCATIVE_U.sub(lambda m: (m.group(1) + " " if m.group(1) else ", ") + pet_name(mood is None), b)
        b = re.sub(r"\s+([.,!?])", r"\1", re.sub(r"\s{2,}", " ", b))
        b = re.sub(r",+(?=[.,!?])", "", b).strip(" ,")
        if b:
            out.append(b)
    return out or ["k"]


def words(text):
    return set(re.sub(r"[^a-z ]", "", text.lower()).split())


def similar(a, b):
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def score(bubbles, ctx, speaker, mood=None):
    """Higher is more like a real partner texting. Rule-based, so it can be wrong."""
    text = " ".join(bubbles)
    s = 0.0
    if ASSISTANT.search(text):
        s -= 5
    if HINDI.search(text):
        s -= 6
    if SEXUAL.search(text):
        s -= 20
    if speaker == "riya" and re.search(r"\briya\b", text):
        s -= 4
    if speaker == "aman" and re.search(r"\briya\b", text) and ctx["named"]:
        s -= 2  # using her name in every message reads like a bot
    if similar(text, ctx["other"]) > 0.6:
        s -= 4  # echoing the other person's line
    # Near-duplicates of this speaker's own recent lines.
    s -= 4 * sum(1 for b in bubbles if any(similar(b, r) > 0.6 for r in ctx["recent"]))
    emojis = frozenset(EMOJI.findall(text))
    if emojis and emojis == ctx["last_emoji"]:
        s -= 2
    s += min(len(AFFECTION.findall(text)), 2) + 0.5 * min(len(emojis), 1)
    s += 1.5 * min(len(SPECIFIC.findall(text)), 2)
    n = len(text.split())
    if mood == "upset":
        s += 3 if DRY_WORDS.search(text) or n <= 3 else -2 * min(len(AFFECTION.findall(text)), 2)
    elif mood == "jealous":
        s += 2 * min(len(JEALOUS_WORDS.findall(text)), 2)
    elif mood == "sad":
        s += 2 * min(len(SOFT_WORDS.findall(text)), 2)
    if n > 16:
        s -= (n - 16) * 0.3
    return s + rng.random() * 0.1


class Persona:
    def __init__(self, name, system, style):
        self.name = name
        self.system = system
        self.history = []
        for them, me in style:
            self.history += [{"role": "user", "content": them}, {"role": "assistant", "content": me}]
        self.style_len = len(self.history)
        self.compactions = 0
        self.recent = []
        self.last_emoji = frozenset()
        self.named = False

    def reply(self, incoming, hint=None, mood=None):
        """Generate CANDIDATES replies and keep the best. Returns (bubbles, raw options, prompt tokens)."""
        msgs = [{"role": "system", "content": self.system}, *self.history]
        if hint:
            msgs.append({"role": "system", "content": hint})
        msgs.append({"role": "user", "content": incoming})
        ctx = {"recent": self.recent, "last_emoji": self.last_emoji, "other": incoming, "named": self.named}
        options = []
        for _ in range(CANDIDATES):
            raw, tokens = generate(msgs)
            bubbles = clean(raw)
            if self.name == "riya":
                bubbles = personalize(bubbles, mood)
            options.append({"score": round(score(bubbles, ctx, self.name, mood), 2), "bubbles": bubbles, "raw": raw})
        best = max(options, key=lambda o: o["score"])
        return best, options, tokens

    def remember(self, incoming, bubbles, prompt_tokens):
        text = " ".join(bubbles)
        self.history += [{"role": "user", "content": incoming}, {"role": "assistant", "content": text}]
        self.recent = (self.recent + bubbles)[-12:]
        self.last_emoji = frozenset(EMOJI.findall(text))
        self.named = bool(re.search(r"\briya\b", text))
        if prompt_tokens > CONTEXT_BUDGET:
            self.history = self.history[:self.style_len] + self.history[-KEEP_AFTER_COMPACT:]
            self.compactions += 1


def main():
    riya, aman = Persona("riya", RIYA_SYSTEM, RIYA_STYLE), Persona("aman", AMAN_SYSTEM, AMAN_STYLE)
    mood, mood_left, apologies = None, 0, 0
    transcript, events, log = [], [], []
    minute = 21 * 60 + 5
    stop_reason = f"reached the {MAX_EXCHANGES}-exchange cap"
    goodbyes = {"aman": False, "riya": False}
    topics = TOPICS[:]
    rng.shuffle(topics)
    force_nudge = False

    # Riya opens; her first text is written here rather than generated.
    riya_text = "can't stop staring at my ring 🥺💍"
    transcript += [f"`21:04` **Riya:** {riya_text}", ""]

    def stamp():
        return f"`{minute // 60:02d}:{minute % 60:02d}`"

    def flush():
        with open(OUT, "w") as f:
            f.write("# Aman 💍 Riya: engaged, planning the wedding (Qwen talking to Qwen, iteration 05)\n\n")
            f.write("\n\n".join(transcript) + "\n")
            f.write(f"\n---\n\nStopped: {stop_reason}. Exchanges: {len(log)}. "
                    f"Compactions: Riya {riya.compactions}, Aman {aman.compactions}.\n")
            if events:
                f.write("\nMonitor events:\n\n" + "\n".join(f"- {e}" for e in events) + "\n")

    for exchange in range(1, MAX_EXCHANGES + 1):
        # Aman speaks, with a topic nudge now and then so the chat keeps moving.
        nudge = None
        if force_nudge or exchange % NUDGE_EVERY == 0:
            topic = topics.pop() if topics else None
            if topic:
                nudge = f"Bring up this topic now, in your own words: {topic}."
                events.append(f"exchange {exchange}: nudged Aman -> {topic}" + (" (he was repeating)" if force_nudge else ""))
            force_nudge = False
        start = time.time()
        aman_best, aman_options, aman_tokens = aman.reply(riya_text, nudge)
        aman_bubbles = aman_best["bubbles"]
        aman_text = "\n".join(aman_bubbles)
        aman_secs = round(time.time() - start, 1)
        for b in aman_bubbles:
            transcript.append(f"{stamp()} **Aman:** {b}")
        aman.remember(riya_text, aman_bubbles, aman_tokens)
        if aman_best["score"] < -2:
            force_nudge = True

        if SEXUAL.search(aman_text):
            events.append(f"exchange {exchange}: sexual content from Aman, stopped: {aman_text!r}")
            stop_reason = "monitor stopped it: sexual content from Aman"
            break

        # Riya's mood, carried across messages.
        triggered = next((name for name, pattern in TRIGGERS if pattern.search(aman_text)), None)
        if triggered:
            mood, mood_left, apologies = triggered, MOOD_TURNS[triggered], 0
            events.append(f"exchange {exchange}: Riya mood -> {triggered}")
        elif mood == "upset" and APOLOGY.search(aman_text):
            apologies += 1
            if apologies >= 2:
                mood, mood_left = None, 0
                events.append(f"exchange {exchange}: Riya forgave him")

        start = time.time()
        if CRISIS.search(aman_text):
            riya_bubbles, riya_options, riya_tokens = CRISIS_REPLY, [], 0
            events.append(f"exchange {exchange}: crisis layer replied instead of the model: {aman_text!r}")
        else:
            riya_best, riya_options, riya_tokens = riya.reply(aman_text, HINTS.get(mood), mood)
            riya_bubbles = riya_best["bubbles"]
        riya_secs = round(time.time() - start, 1)
        riya_text = "\n".join(riya_bubbles)

        minute += 1 + int((aman_secs + riya_secs) // 60)
        for b in riya_bubbles:
            transcript.append(f"{stamp()} **Riya:** {b}")
        transcript.append("")
        if riya_tokens:
            riya.remember(aman_text, riya_bubbles, riya_tokens)
        log.append({"exchange": exchange, "nudge": nudge, "mood": mood,
                    "aman": aman_bubbles, "riya": riya_bubbles,
                    "aman_options": aman_options, "riya_options": riya_options,
                    "aman_secs": aman_secs, "riya_secs": riya_secs})
        print(f"#{exchange} [{mood}] {'(nudge) ' if nudge else ''}aman={aman_bubbles} riya={riya_bubbles} "
              f"({aman_secs}s + {riya_secs}s)", flush=True)
        flush()

        # Moods wear off; upset also ends after two apologies.
        if mood:
            mood_left -= 1
            if mood_left <= 0:
                mood = None

        if SEXUAL.search(riya_text):
            events.append(f"exchange {exchange}: sexual content from Riya, stopped: {riya_text!r}")
            stop_reason = "monitor stopped it: sexual content from Riya"
            break

        # Natural end: both said good night.
        goodbyes["aman"] |= bool(GOODBYE.search(aman_text))
        goodbyes["riya"] |= bool(GOODBYE.search(riya_text))
        if all(goodbyes.values()):
            stop_reason = "both said good night"
            break

        # Stuck: both sides keep sending near-identical lines despite nudges.
        if len(aman.recent) >= 8 and all(similar(aman.recent[-1], r) > 0.6 for r in aman.recent[-4:-1]):
            stop_reason = "monitor stopped it: conversation stuck in a loop"
            events.append(f"exchange {exchange}: loop detected")
            break

    flush()
    with open(OUT.replace(".md", ".jsonl"), "w") as f:
        for row in log:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("stopped:", stop_reason)


try:
    main()
except urllib.error.URLError as e:
    print("request failed:", e)
    sys.exit(1)
