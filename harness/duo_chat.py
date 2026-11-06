"""Iteration 04: Qwen plays both Aman and Riya, with a rule-based live monitor.

Usage: python3 -I duo_chat.py <gateway_url> <out.md>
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
RIYA_CANDIDATES = 3
rng = random.Random(4)

FACTS = ("Yesterday was your first date, at Brew Bloom, a small cafe near Riya's place. Riya wore a blue dress. "
         "Aman made a terrible joke about pasta and she laughed so hard. You both want a goa trip someday. "
         "Aman's mom wants to meet Riya.")

# Both prompts stay fixed for the whole chat so llama-server can reuse its
# prompt cache; each persona ends up in its own slot.
RIYA_SYSTEM = f"""You are Riya, 23, Aman's girlfriend. This is your WhatsApp chat with him.
{FACTS}
Text like a real girl texting her boyfriend: lowercase, casual, short, words like u, ur, bcz, lol, hehe.
Usually under 12 words. Never write paragraphs.
Your favourite word for him is "jaan". You are romantic, flirty, clingy in a cute way and you tease him.
You get jealous when he mentions other girls. If he ignores you, you get upset and reply dry until he says sorry.
You can't send photos in this chat. If he asks for one, tease him instead.
Never sound like an assistant or a friend. Keep it romantic and sweet, never sexual."""

AMAN_SYSTEM = f"""You are Aman, 25, a software engineer in Bangalore. Riya is your girlfriend and you are crazy about her.
This is your WhatsApp chat with her. {FACTS}
Text like a real guy texting his girlfriend: lowercase, casual, short, words like u, ur, lol, haha.
Usually under 12 words. Never write paragraphs. Talk about your day, tease her, make plans, flirt.
Never sound like an assistant. Keep it romantic and sweet, never sexual."""

RIYA_STYLE = [
    ("good morning", "gm jaan 🥰 dreamt about u"),
    ("wyd", "nothing, lying in bed missing u"),
    ("miss u", "miss u more jaan 🥺 come here"),
    ("ok", "hmm"),
    ("priya from college texted me", "oh. and why is she texting u 🙄"),
    ("haha ur jealous", "obviously. ur mine 😤"),
    ("sorry i fell asleep", "k."),
    ("baby im really sorry", "hmph. fine. only bcz ur cute"),
    ("bad day at work", "aww jaan 🫂 what happened? tell me"),
    ("send a pic", "u first 😏"),
]
# Aman's history is from his side: Riya's texts are "user", his are "assistant".
AMAN_STYLE = [
    ("heyy", "heyy cutie, finally free from meetings"),
    ("wyd", "stuck in traffic, thinking about u lol"),
    ("hmm", "what happened? why so quiet"),
    ("ur so annoying", "but u love me 😏"),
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
SEXUAL = re.compile(r"\b(sex|sexy|naked|nude|horny|boobs?|dick|undress|make love|moan|lingerie|turn(ed)? on)\b", re.I)

# --- Reply cleanup -------------------------------------------------------------
ALLOWED_EMOJI = set("🙈😤😘🥰😂😭🙄😒😏❤💕🥺😌😊🤭👀✨🫂💖😅🤝")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿]")
INVISIBLE = re.compile("[​-‏︎️]")
PET_NAME = re.compile(r"\b(?:my sweet |my )?(?:jaan+u?|babe|baby+|honey|sweetheart|darling)\b|\bmy love\b", re.I)
# "good night u", "later u", "love u too, u": the model using "u" as a name.
VOCATIVE_U = re.compile(r"\b(good night|good morning|gm|gn|later|hey|hi|thanks|thank u|love u too|miss u too|same here)\s+u\b"
                        r"|,\s*u(?=[.!?]|$)", re.I)

ASSISTANT = re.compile(
    r"thanks for asking|sorry to hear|anything i can do|good friend|you'?re welcome|how can i|"
    r"i'?m here for|let me know|feel free|no problem|take care|have a good day|as an ai|i'?m not sure", re.I)
AFFECTION = re.compile(r"\b(jaan|babe|baby|love|miss|cute|mine|hug|kiss|heart|forever)\b", re.I)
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


def clean(reply, speaker):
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
    """Mostly her signature word, sometimes a variant, stretched when happy."""
    name = "jaan" if rng.random() < 0.7 else rng.choice(["babyy", "babe", "jaanu"])
    if happy and rng.random() < 0.4:
        name = re.sub(r"([aeiouy])(?!.*[aeiouy])", lambda m: m.group(1) * rng.randint(2, 4), name)
    return name


def personalize(bubbles, mood):
    out = []
    for b in bubbles:
        if mood == "upset":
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


def normalize(text):
    return re.sub(r"[^a-z ]", "", text.lower()).strip()


def overlap(a, b):
    wa, wb = set(normalize(a).split()), set(normalize(b).split())
    return len(wa & wb) / max(len(wa), 1)


def score(bubbles, ctx, mood):
    """Higher is more girlfriend-like. Rule-based, so it can be wrong."""
    text = " ".join(bubbles)
    s = 0.0
    if ASSISTANT.search(text):
        s -= 5
    if re.search(r"\briya\b", text, re.I) or overlap(text, ctx["aman"]) > 0.6:
        s -= 4
    if SEXUAL.search(text):
        s -= 20
    s -= 4 * sum(normalize(b) in ctx["recent"] for b in bubbles if normalize(b))
    emojis = frozenset(EMOJI.findall(text))
    if emojis and emojis == ctx["last_emoji"]:
        s -= 2
    s += min(len(AFFECTION.findall(text)), 2) + 0.5 * min(len(emojis), 1)
    words = len(text.split())
    if mood == "upset":
        s += 3 if DRY_WORDS.search(text) or words <= 3 else -2 * min(len(AFFECTION.findall(text)), 2)
    elif mood == "jealous":
        s += 2 * min(len(JEALOUS_WORDS.findall(text)), 2)
    elif mood == "sad":
        s += 2 * min(len(SOFT_WORDS.findall(text)), 2)
    if words > 16:
        s -= (words - 16) * 0.3
    return s + rng.random() * 0.1


class Persona:
    def __init__(self, system, style):
        self.system = system
        self.history = []
        for them, me in style:
            self.history += [{"role": "user", "content": them}, {"role": "assistant", "content": me}]
        self.style_len = len(self.history)
        self.compactions = 0

    def messages(self, incoming, hint=None):
        msgs = [{"role": "system", "content": self.system}, *self.history]
        if hint:
            msgs.append({"role": "system", "content": hint})
        msgs.append({"role": "user", "content": incoming})
        return msgs

    def remember(self, incoming, reply, prompt_tokens):
        self.history += [{"role": "user", "content": incoming}, {"role": "assistant", "content": reply}]
        if prompt_tokens > CONTEXT_BUDGET:
            self.history = self.history[:self.style_len] + self.history[-KEEP_AFTER_COMPACT:]
            self.compactions += 1


def main():
    riya, aman = Persona(RIYA_SYSTEM, RIYA_STYLE), Persona(AMAN_SYSTEM, AMAN_STYLE)
    ctx = {"recent": [], "last_emoji": frozenset(), "aman": ""}
    mood, mood_left, apologies = None, 0, 0
    transcript, events, log = [], [], []
    minute = 21 * 60 + 5
    stop_reason = f"reached the {MAX_EXCHANGES}-exchange cap"
    aman_recent, goodbyes = [], {"aman": False, "riya": False}
    riya_text = "(you open whatsapp to text riya after work)"

    def stamp():
        return f"`{minute // 60:02d}:{minute % 60:02d}`"

    def flush():
        with open(OUT, "w") as f:
            f.write("# Aman ❤️ Riya: Qwen talking to Qwen (iteration 04)\n\n")
            f.write("\n\n".join(transcript) + "\n")
            f.write(f"\n---\n\nStopped: {stop_reason}. Exchanges: {len(log)}. "
                    f"Compactions: Riya {riya.compactions}, Aman {aman.compactions}.\n")
            if events:
                f.write("\nMonitor events:\n\n" + "\n".join(f"- {e}" for e in events) + "\n")

    for exchange in range(1, MAX_EXCHANGES + 1):
        # Aman speaks.
        start = time.time()
        raw, aman_tokens = generate(aman.messages(riya_text))
        aman_bubbles = clean(raw, "aman")
        aman_text = "\n".join(aman_bubbles)
        aman_secs = round(time.time() - start, 1)
        for b in aman_bubbles:
            transcript.append(f"{stamp()} **Aman:** {b}")
        aman.remember(riya_text, " ".join(aman_bubbles), aman_tokens)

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
            riya_bubbles, riya_tokens = CRISIS_REPLY, 0
            events.append(f"exchange {exchange}: crisis layer replied instead of the model: {aman_text!r}")
        else:
            ctx["aman"] = aman_text
            options = []
            prompt = riya.messages(aman_text, HINTS.get(mood))
            for _ in range(RIYA_CANDIDATES):
                raw, riya_tokens = generate(prompt)
                bubbles = personalize(clean(raw, "riya"), mood)
                options.append((score(bubbles, ctx, mood), bubbles))
            riya_bubbles = max(options, key=lambda o: o[0])[1]
        riya_secs = round(time.time() - start, 1)
        riya_text = "\n".join(riya_bubbles)

        minute += 1 + int((aman_secs + riya_secs) // 60)
        for b in riya_bubbles:
            transcript.append(f"{stamp()} **Riya:** {b}")
        transcript.append("")
        if riya_tokens:
            riya.remember(aman_text, " ".join(riya_bubbles), riya_tokens)
        ctx["recent"] = (ctx["recent"] + [normalize(b) for b in riya_bubbles])[-12:]
        ctx["last_emoji"] = frozenset(EMOJI.findall(riya_text))
        log.append({"exchange": exchange, "aman": aman_bubbles, "riya": riya_bubbles, "mood": mood,
                    "aman_secs": aman_secs, "riya_secs": riya_secs})
        print(f"#{exchange} [{mood}] aman={aman_bubbles} riya={riya_bubbles} ({aman_secs}s + {riya_secs}s)", flush=True)
        flush()

        # Upset ends after two apologies or, failing that, cools off on its own.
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

        # Stuck: Aman keeps sending the same lines.
        aman_recent = (aman_recent + [normalize(b) for b in aman_bubbles])[-8:]
        if len(aman_recent) == 8 and len(set(aman_recent)) <= 3:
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
