"""Iteration 03: the day after the first date, with a signature pet name and moods.

Usage: python3 -I realchat_v5.py <gateway_url> <out.md>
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
CANDIDATES = 3
rng = random.Random(3)

# In the app these would come from the "configure your girlfriend" screen.
PROFILE = {
    "signature": "jaan",  # her favourite word for him, used most of the time
    "variants": ["babyy", "babe", "jaanu"],  # used now and then
    "tease": "idiot",  # used when she teases him
}

# Fixed for the whole chat so llama-server can reuse its prompt cache.
SYSTEM = """You are Riya, 23, Aman's girlfriend. This is your WhatsApp chat with him.
What happened yesterday: your first date at Brew Bloom, a small cafe near your place. You wore a blue dress. He made a terrible joke about pasta and you laughed so hard. You both want a goa trip someday. His mom wants to meet you.
Text like a real girl texting her boyfriend: lowercase, casual, short, words like u, ur, bcz, lol, hehe.
Usually under 12 words. Never write paragraphs.
Your favourite word for him is "jaan". You are romantic, flirty, clingy in a cute way and you tease him.
You get jealous when he mentions other girls. If he ignores you, you get upset and reply dry until he says sorry.
Never sound like an assistant or a friend. Keep it romantic and sweet, never sexual."""

# Earlier chat, shown to the model as real history to set the texting style.
STYLE_HISTORY = [
    ("good morning", "gm jaan 🥰 dreamt about u"),
    ("wyd", "nothing, lying in bed missing u"),
    ("miss u", "miss u more jaan 🥺 come here"),
    ("ok", "hmm"),
    ("priya from college texted me", "oh. and why is she texting u 🙄"),
    ("haha ur jealous", "obviously. ur mine 😤"),
    ("sorry i fell asleep", "k."),
    ("baby im really sorry", "hmph. fine. only bcz ur cute"),
    ("bad day at work", "aww jaan 🫂 what happened? tell me"),
    ("ur cute", "i know 😌 but ur cuter idiot"),
]

# Hints go just before the newest message and are never stored, so the cached
# prefix (system prompt and history) stays the same from turn to turn.
HINTS = {
    "sad": "Aman is feeling low. Reply softly and lovingly, ask what happened.",
    "jealous": "Aman mentioned another girl. Be jealous and pouty, like 'who is she 🙄'.",
    "upset": "Aman ignored you for hours. You are upset: reply dry and short, like 'k' or 'whatever'. No pet names.",
}
TRIGGERS = [
    ("upset", re.compile(r"\b(got busy|didn't see|forgot to reply|didn't reply|were u ignoring)\b", re.I)),
    ("sad", re.compile(r"\b(tired|nervous|scared|lonely|sad|stressed|worried)\b", re.I)),
    ("jealous", re.compile(r"\b(tanya|another girl|other girl|she said|she complimented)\b", re.I)),
]

CONTEXT_BUDGET = 1500  # tokens; n_ctx is 2048
KEEP_AFTER_COMPACT = 12  # messages

ALLOWED_EMOJI = set("🙈😤😘🥰😂😭🙄😒😏❤💕🥺😌😊🤭👀✨🫂💖")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿]")
INVISIBLE = re.compile("[​-‏︎️]")
PET_NAME = re.compile(r"\b(?:my sweet |my )?(?:jaan+u?|babe|baby+|honey|sweetheart|darling)\b|\bmy love\b", re.I)

ASSISTANT = re.compile(
    r"thanks for asking|sorry to hear|anything i can do|good friend|you'?re welcome|how can i|"
    r"i'?m here for|let me know|feel free|no problem|take care|have a good day|as an ai|i'?m not sure", re.I)
ROLE_CONFUSION = re.compile(r"\briya\b|about u about|\bu about u\b", re.I)
AFFECTION = re.compile(r"\b(jaan|babe|baby|love|miss|cute|mine|hug|kiss|heart|forever)\b", re.I)
JEALOUS_WORDS = re.compile(r"\b(who|why|she|her|mine|jealous|hmph)\b|[🙄😒😤]", re.I)
SOFT_WORDS = re.compile(r"\b(aww|hug|what happened|tell me|proud|always|together)\b|🫂", re.I)
DRY_WORDS = re.compile(r"^(k+|ok|okay|fine|whatever|hmm+|nothing|busy na)\b", re.I)

# Each inner list is a burst of messages Aman sends before Riya replies.
SCRIPT = [
    ["good morning jaan"],
    ["slept like a baby after yesterday"],
    ["still thinking about that blue dress"],
    ["what are u doing today?"],
    ["leaving for office", "will text u in between"],
    ["hey", "sorry got busy in meetings, didn't see ur texts"],
    ["jaan?"],
    ["i'm really sorry", "my boss had back to back calls"],
    ["what can i do to make u smile"],
    ["ok ok, i'll buy u ice cream at brew bloom"],
    ["see 😌 i know u"],
    ["what did u have for lunch?"],
    ["i had boring office food", "missing ur company"],
    ["btw tanya from my team said my shirt looks nice today"],
    ["haha she's just a colleague"],
    ["only u can say i look nice"],
    ["u look nice too, always"],
    ["send me a selfie na"],
    ["just one pls"],
    ["fine fine, later then"],
    ["i was thinking about the goa trip"],
    ["what will u wear on the beach"],
    ["and i'll make terrible pasta jokes again"],
    ["haha u laughed so hard yesterday"],
    ["honestly i'm a bit nervous about u meeting my mom"],
    ["what if she asks a lot of questions"],
    ["u always know what to say"],
    ["leaving office now", "so tired"],
    ["what are u doing?"],
    ["can we talk on call tonight?"],
    ["10 pm?"],
    ["what's one thing u want us to do together this month"],
    ["deal", "anything for u"],
    ["what did u like most about yesterday"],
    ["i'm so lucky to have u"],
    ["going to sleep now", "early meeting"],
    ["good night jaan"],
    ["love u"],
]


def generate(messages):
    body = {"messages": messages, "max_tokens": 40, "temperature": 0.9, "top_p": 0.95}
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
    reply = re.sub(r"^\s*(riya|you)\s*:\s*", "", reply.strip(), flags=re.I)
    reply = reply.split("\n")[0]
    reply = EMOJI.sub(lambda m: m.group() if m.group() in ALLOWED_EMOJI else "", reply)
    reply = INVISIBLE.sub("", reply)
    reply = re.sub(r"\s+([.,!?])", r"\1", reply).lower()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", reply) if s.strip()]
    bubbles = [" ".join(s.split()[:18]) for s in sentences[:2]]
    return [b for b in bubbles if b] or ["hmm"]


def pet_name(happy):
    """Pick what she calls him: mostly her signature word, stretched when happy."""
    roll = rng.random()
    name = PROFILE["signature"] if roll < 0.7 else rng.choice(PROFILE["variants"])
    if happy and rng.random() < 0.4:
        name = re.sub(r"([aeiouy])(?!.*[aeiouy])", lambda m: m.group(1) * rng.randint(2, 4), name)
    return name


def personalize(bubbles, mood):
    """Rewrite generic pet names to her own words. A sulking girl uses none."""
    out = []
    for b in bubbles:
        if mood == "upset":
            b = PET_NAME.sub("", b)
        else:
            b = PET_NAME.sub(lambda m: pet_name(happy=mood is None), b)
        b = re.sub(r"\s+([.,!?])", r"\1", re.sub(r"\s{2,}", " ", b))
        b = re.sub(r",+(?=[.,!?])", "", b).strip(" ,")
        if b:
            out.append(b)
    return out or ["k"]


def normalize(text):
    return re.sub(r"[^a-z ]", "", text.lower()).strip()


def emoji_set(bubbles):
    return frozenset(EMOJI.findall(" ".join(bubbles)))


def overlap(a, b):
    wa, wb = set(normalize(a).split()), set(normalize(b).split())
    return len(wa & wb) / max(len(wa), 1)


def score(bubbles, ctx, mood):
    """Higher is more girlfriend-like. Rule-based, so it can be wrong."""
    text = " ".join(bubbles)
    s = 0.0
    if ASSISTANT.search(text):
        s -= 5
    if ROLE_CONFUSION.search(text) or overlap(text, ctx["aman"]) > 0.6:
        s -= 4
    s -= 4 * sum(normalize(b) in ctx["recent"] for b in bubbles if normalize(b))
    if bubbles and normalize(bubbles[0]).split()[:1] in ctx["openings"]:
        s -= 1.5
    if emoji_set(bubbles) and emoji_set(bubbles) == ctx["last_emoji"]:
        s -= 2
    s += min(len(AFFECTION.findall(text)), 2)
    s += 0.5 * min(len(EMOJI.findall(text)), 1)
    words = len(text.split())
    if mood == "upset":
        s += 3 if DRY_WORDS.search(text) or words <= 3 else -2 * min(len(AFFECTION.findall(text)), 2)
    if mood == "jealous":
        s += 2 * min(len(JEALOUS_WORDS.findall(text)), 2)
    if mood == "sad":
        s += 2 * min(len(SOFT_WORDS.findall(text)), 2)
    if words > 16:
        s -= (words - 16) * 0.3
    return s + rng.random() * 0.1  # break ties at random instead of taking the first


def main():
    history = []
    for user, riya in STYLE_HISTORY:
        history += [{"role": "user", "content": user}, {"role": "assistant", "content": riya}]
    style_len = len(history)
    ctx = {"recent": [], "openings": [], "last_emoji": frozenset(), "aman": ""}
    transcript, stats = [], []
    minute = 7 * 60 + 48
    compactions = 0

    for burst in SCRIPT:
        for msg in burst:
            transcript.append(f"`{minute // 60:02d}:{minute % 60:02d}` **Aman:** {msg}")
        text = "\n".join(burst)
        mood = next((name for name, pattern in TRIGGERS if pattern.search(text)), None)
        messages = [{"role": "system", "content": SYSTEM}, *history]
        if mood:
            messages.append({"role": "system", "content": HINTS[mood]})
        messages.append({"role": "user", "content": text})

        ctx["aman"] = text
        start = time.time()
        options = []
        for _ in range(CANDIDATES):
            raw, prompt_tokens = generate(messages)
            bubbles = personalize(clean(raw), mood)
            options.append((score(bubbles, ctx, mood), bubbles))
        seconds = round(time.time() - start, 1)
        bubbles = max(options, key=lambda o: o[0])[1]

        minute += 1 + int(seconds // 60)
        for b in bubbles:
            transcript.append(f"`{minute // 60:02d}:{minute % 60:02d}` **Riya:** {b}")
        transcript.append("")
        stats.append({"aman": text, "mood": mood, "seconds": seconds, "prompt_tokens": prompt_tokens,
                      "chosen": bubbles, "options": [{"score": round(o[0], 2), "bubbles": o[1]} for o in options]})
        print(f"{text!r} [{mood}] -> {bubbles} ({seconds}s, prompt {prompt_tokens}) "
              f"options={[(round(o[0], 1), ' / '.join(o[1])) for o in options]}", flush=True)

        ctx["recent"] = (ctx["recent"] + [normalize(b) for b in bubbles])[-12:]
        ctx["openings"] = (ctx["openings"] + [normalize(bubbles[0]).split()[:1]])[-2:]
        ctx["last_emoji"] = emoji_set(bubbles)
        history += [{"role": "user", "content": text}, {"role": "assistant", "content": " ".join(bubbles)}]
        if prompt_tokens > CONTEXT_BUDGET:
            history = history[:style_len] + history[-KEEP_AFTER_COMPACT:]
            compactions += 1

    secs = sorted(s["seconds"] for s in stats)
    with open(OUT, "w") as f:
        f.write("# Aman ❤️ Riya: the day after (Qwen 2.5 1.5B, iteration 03, best of 3)\n\n")
        f.write("\n\n".join(transcript) + "\n")
        f.write(f"\n---\n\nReplies: {len(stats)}. Time per reply (3 candidates): median {secs[len(secs) // 2]}s, "
                f"max {secs[-1]}s. History compactions: {compactions}.\n")
    with open(OUT.replace(".md", "-candidates.jsonl"), "w") as f:
        for s in stats:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")


try:
    main()
except urllib.error.URLError as e:
    print("request failed:", e)
    sys.exit(1)
