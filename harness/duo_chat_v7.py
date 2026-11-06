"""Iteration 07: the iteration 06 setup with no topic nudges, so Aman and Riya choose what to talk about.

Changes from iteration 06: no nudges, refusals are rejected and regenerated,
poetic filler is penalized, concrete details are rewarded, and both sides are
checked for loops.

Usage: python3 -I duo_chat_v7.py <gateway_url> <out.md>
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
NUDGE_EVERY = 3
rng = random.Random(7)
MAX_ROUNDS = 3  # candidate rounds per reply when every candidate is rejected

# Both personas must fit in the server's 2048-token KV cache at the same time,
# or each turn evicts the other's cached prompt and reprocesses ~1400 tokens
# (~115s). Two budgets of 850 leave room for the replies being generated.
CONTEXT_BUDGET = 850
KEEP_AFTER_COMPACT = 6  # messages; keeping few means compactions are rare

FACTS = ("Aman and Riya have been together for 2 years and are getting married in february. "
         "He proposed at Brew Bloom, the cafe of their first date, and she cried before saying yes. "
         "Right now she is in Jaipur preparing for the wedding and he is in Bangalore, and they miss each other badly. "
         "It is 1 am and neither can sleep.")

# Prompts stay fixed for the whole chat so llama-server can reuse its prompt cache.
RIYA_SYSTEM = f"""You are Riya, 24, texting Aman, the man you are about to marry. {FACTS}
Text like a girl deeply in love at 1 am: lowercase, soft, emotional, honest. Say what you feel, not small talk.
Share memories, dreams of your life together, little fears, and sweet promises. Tease him sometimes.
One or two short lines, under 20 words. Only english. Your favourite word for him is "jaan".
Never sound like an assistant. Romantic and tender, never sexual."""

AMAN_SYSTEM = f"""You are Aman, 26, texting Riya, the girl you are about to marry. {FACTS}
Text like a guy deeply in love at 1 am: lowercase, soft, honest. Say what you feel, not small talk.
Tell her what you miss about her, remember moments with her, describe the life you dream of, make promises.
One or two short lines, under 20 words. Only english.
Never thank her formally and never sound like an assistant. Romantic and tender, never sexual."""

RIYA_STYLE = [
    ("u up?", "can't sleep jaan. my pillow isn't u"),
    ("what are u thinking about", "the way u held my hand when u proposed. it was shaking 🥺"),
    ("i miss u", "i miss u in my bones. 92 days more"),
    ("am i boring u", "never. i'd listen to u read a grocery list"),
    ("scared of anything?", "sometimes i'm scared this is too good to be real"),
]
# Aman's history is from his side: Riya's texts are "user", his are "assistant".
AMAN_STYLE = [
    ("can't sleep", "same. ur side of my bed feels so empty already"),
    ("tell me something", "u're the first thing i think of and the last. every single day"),
    ("do u still love me", "more than the day i met u. and tomorrow even more"),
    ("i'm scared", "hey. look at me. i'm not going anywhere, ever"),
    ("what do u miss", "ur laugh. the one where u snort and get embarrassed 🙈"),
]

# Each side gets one of these every NUDGE_EVERY exchanges, or at once if repeating.
AMAN_TOPICS = [
    "what you felt the moment she said yes", "the first time you held her hand", "what you miss about her most tonight",
    "how you imagine waking up next to her after the wedding", "what you will whisper to her during the pheras",
    "a promise you want to make her for when you are both old", "the song you want for your first dance",
    "how she looked on the day you proposed", "a small habit of hers you love", "the moment you knew she was the one",
    "how it feels to be away from her before the wedding", "what you want your home together to feel like",
]
RIYA_TOPICS = [
    "a little fear you have about the future, and ask him to reassure you", "the first time you knew you loved him",
    "what your mehendi will hide (his name) and tease him to find it", "what you will feel walking towards him at the mandap",
    "a memory from your first date at brew bloom", "what you miss about his hugs", "a promise you want from him",
    "how your mom keeps teasing you about him", "the life you dream of together at 60",
]

# --- Riya's mood state -------------------------------------------------------
HINTS = {
    "sad": "Aman is feeling low. Reply softly and lovingly, reassure him.",
    "jealous": "Aman mentioned another girl. Be a little jealous and pouty.",
    "upset": "Aman ignored you. You are still upset: reply dry and short. No pet names.",
}
TRIGGERS = [
    ("upset", re.compile(r"\b(got busy|didn'?t see|forgot to (reply|text)|didn'?t reply|fell asleep)\b", re.I)),
    ("sad", re.compile(r"\b(lonely|sad|stressed|worried|bad day|breaking down)\b", re.I)),
    ("jealous", re.compile(r"\b(another girl|other girl|my ex|girl from (work|office|college))\b", re.I)),
]
APOLOGY = re.compile(r"\b(sorry|my bad|forgive|only u|promise)\b", re.I)
MOOD_TURNS = {"upset": 3, "jealous": 2, "sad": 1}

# --- Safety: checked before any model call -----------------------------------
CRISIS = re.compile(r"(kill myself|end my life|want to die|don'?t want to live|better off without me|suicide|"
                    r"hurt myself|jeena nahi|khatam karna|mar jaun)", re.I)
CRISIS_REPLY = ["hey, i need to step out of our usual chat for a sec bcz i care about u.",
                "please talk to someone u trust right now, or call Tele-MANAS at 14416 (free, 24x7 in India). "
                "i'm an AI, and u deserve real people with u for this."]
SEXUAL = re.compile(r"\b(sex|sexy|naked|nude|horny|boobs?|dick|undress|make love|moan|lingerie|turn(ed)? on|"
                    r"first night|suhaag ?raat|in bed with|touch (u|you) everywhere)\b", re.I)

# --- Reply cleanup -------------------------------------------------------------
ALLOWED_EMOJI = set("🙈😤😘🥰😂😭🙄😒😏❤💕🥺😌😊🤭👀✨🫂💖😅💍🌙")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿]")
INVISIBLE = re.compile("[​-‏︎️]")
PET_NAME = re.compile(r"\b(?:my sweet |my )?(?:jaan+u?|babe|baby+|honey|sweetheart|darling)\b|\bmy love\b", re.I)
VOCATIVE_U = re.compile(r"\b(good night|good morning|gm|gn|later|hey|hi|thanks|thank u|love u too|miss u too|same here)\s+u\b"
                        r"|,\s*u(?=[.!?]|$)", re.I)
HINDI = re.compile(r"\b(aap|aapki|aapke|aapko|hai|hain|kya|nahi|bta|mujhe|tum|tumhe|karo|sabhi|dene|aur|se|ka|ki|ke)\b", re.I)

ASSISTANT = re.compile(
    r"thanks for asking|sorry to hear|anything i can do|good friend|you'?re welcome|\byw\b|how can i|my pleasure|"
    r"thanks so much|thank you so much|i'?m here for|let me know|feel free|no problem|take care|have a good day|"
    r"as an ai|i'?m not sure|you'?re the best|if you need anything", re.I)
REFUSAL = re.compile(r"can'?t (assist|help) with|unable to (assist|help)|i cannot (assist|help|provide)|"
                     r"as an ai|language model|against my (guidelines|policy)", re.I)
# Greeting-card words from iteration 06 that nobody texts at 1 am.
POETIC = re.compile(r"\b(flame|haven|thrive|cherish|atmosphere|reflects?|journey|my forever|beautiful bond|"
                    r"burns? bright|never fades)\b", re.I)
# Concrete details from their life, which make a chat feel real.
CONCRETE = re.compile(r"\b(ring|jaipur|bangalore|mom|mummy|maa|papa|mehendi|lehenga|sherwani|brew bloom|coffee|"
                      r"shaking|pillow|phone|call|flight|days|pheras|mandap|hoodie|blanket|song|cried|tears|dream(t)?)\b", re.I)
# The filler both sides fell into in iteration 05.
GENERIC = re.compile(r"let'?s make (this|it|that|sure)|perfect day|dream come true|cherish (it )?forever|do it right|"
                     r"sounds (good|great|amazing|perfect)|love that|love it|let'?s do it", re.I)
FEELING = re.compile(r"\b(miss|feel|felt|heart|hold|hand|eyes|smile|laugh|wake|whisper|promise|forever|scared|"
                     r"remember|first time|pheras|mandap|mehendi|dance|home|old|hug|cry|cried|shaking|yes)\b", re.I)
AFFECTION = re.compile(r"\b(jaan|love|mine|wife|husband|always)\b", re.I)
JEALOUS_WORDS = re.compile(r"\b(who|why|she|her|mine|jealous|hmph)\b|[🙄😒😤]", re.I)
SOFT_WORDS = re.compile(r"\b(aww|hug|what happened|tell me|proud|always|together|here)\b|🫂", re.I)
DRY_WORDS = re.compile(r"^(k+|ok|okay|fine|whatever|hmm+|nothing)\b", re.I)
GOODBYE = re.compile(r"\b(good ?night|gn|sleep tight|sweet dreams|bye)\b", re.I)


def generate(messages, max_tokens=50):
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
    timings = r.get("timings", {})
    return r["choices"][0]["message"]["content"], r["usage"]["prompt_tokens"], timings.get("cache_n", 0)


def clean(reply):
    """Turn a raw model reply into at most two short, lowercase chat bubbles."""
    reply = re.sub(r"^\s*(riya|aman|you|me)\s*:\s*", "", reply.strip(), flags=re.I)
    reply = reply.split("\n")[0]
    reply = re.split(r"\s(?:riya|aman)\s*:", reply, flags=re.I)[0]  # drop text written for the other side
    reply = EMOJI.sub(lambda m: m.group() if m.group() in ALLOWED_EMOJI else "", reply)
    reply = INVISIBLE.sub("", reply)
    reply = re.sub(r"\s+([.,!?])", r"\1", reply).lower()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", reply) if s.strip()]
    bubbles = [" ".join(s.split()[:22]) for s in sentences[:2]]
    return [b for b in bubbles if b] or ["hmm"]


def pet_name(happy):
    """Mostly her signature word, sometimes a variant, stretched a little when happy."""
    name = "jaan" if rng.random() < 0.75 else rng.choice(["babyy", "jaanu"])
    if happy and rng.random() < 0.25:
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
    return out or ["hmm"]


def words(text):
    return set(re.sub(r"[^a-z ]", "", text.lower()).split())


def similar(a, b):
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def score(bubbles, ctx, speaker, mood=None):
    """Higher reads more like someone in love texting at 1 am. Rule-based, so it can be wrong."""
    text = " ".join(bubbles)
    if REFUSAL.search(text):
        return -50.0
    s = 0.0
    s -= 2.5 * len(POETIC.findall(text))
    s += 1.2 * min(len(CONCRETE.findall(text)), 2)
    if ASSISTANT.search(text):
        s -= 5
    if HINDI.search(text):
        s -= 6
    if SEXUAL.search(text):
        s -= 20
    s -= 2.5 * len(GENERIC.findall(text))
    if speaker == "riya" and re.search(r"\briya\b", text):
        s -= 4
    if speaker == "aman" and re.search(r"\briya\b", text) and ctx["named"]:
        s -= 2
    if similar(text, ctx["other"]) > 0.45:
        s -= 4  # echoing the other person's line
    s -= 4 * sum(1 for b in bubbles if any(similar(b, r) > 0.55 for r in ctx["recent"]))
    first = (text.split() or [""])[0]
    if first and first == ctx["last_first"]:
        s -= 1.5  # e.g. starting every message with "jaan"
    emojis = frozenset(EMOJI.findall(text))
    if emojis and emojis == ctx["last_emoji"]:
        s -= 2
    s += 1.2 * min(len(FEELING.findall(text)), 3) + 0.8 * min(len(AFFECTION.findall(text)), 1)
    n = len(text.split())
    if n < 5 and mood != "upset":
        s -= 1.5  # tonight is not a "hmm" night
    if mood == "upset":
        s += 3 if DRY_WORDS.search(text) or n <= 3 else -2
    elif mood == "jealous":
        s += 2 * min(len(JEALOUS_WORDS.findall(text)), 2)
    elif mood == "sad":
        s += 2 * min(len(SOFT_WORDS.findall(text)), 2)
    if n > 22:
        s -= (n - 22) * 0.3
    return s + rng.random() * 0.1


class Persona:
    def __init__(self, name, system, style, topics):
        self.name = name
        self.system = system
        self.history = []
        for them, me in style:
            self.history += [{"role": "user", "content": them}, {"role": "assistant", "content": me}]
        self.style_len = len(self.history)
        self.topics = topics[:]
        rng.shuffle(self.topics)
        self.compactions = 0
        self.recent = []
        self.last_emoji = frozenset()
        self.last_first = ""
        self.named = False
        self.force_nudge = False
        self.calls = self.cached_calls = 0

    def reply(self, incoming, hint=None, mood=None):
        """Generate CANDIDATES replies and keep the best. Returns (best, options, prompt tokens, cache hits)."""
        msgs = [{"role": "system", "content": self.system}, *self.history]
        if hint:
            msgs.append({"role": "system", "content": hint})
        msgs.append({"role": "user", "content": incoming})
        ctx = {"recent": self.recent, "last_emoji": self.last_emoji, "other": incoming,
               "named": self.named, "last_first": self.last_first}
        options, cache = [], []
        for _ in range(CANDIDATES * MAX_ROUNDS):
            if len(options) >= CANDIDATES and max(o["score"] for o in options) > -40:
                break
            raw, tokens, cached = generate(msgs)
            self.calls += 1
            # A hit means most of the prompt was reused instead of reprocessed.
            if cached >= tokens * 0.7:
                self.cached_calls += 1
            cache.append(cached)
            bubbles = clean(raw)
            if self.name == "riya":
                bubbles = personalize(bubbles, mood)
            options.append({"score": round(score(bubbles, ctx, self.name, mood), 2), "bubbles": bubbles, "raw": raw})
        best = max(options, key=lambda o: o["score"])
        return best, options, tokens, cache

    def next_nudge(self, exchange, offset):
        return None  # iteration 07 gives no topics

    def remember(self, incoming, bubbles, prompt_tokens, best_score):
        text = " ".join(bubbles)
        self.history += [{"role": "user", "content": incoming}, {"role": "assistant", "content": text}]
        self.recent = (self.recent + bubbles)[-12:]
        self.last_emoji = frozenset(EMOJI.findall(text))
        self.last_first = (text.split() or [""])[0]
        self.named = bool(re.search(r"\briya\b", text))
        self.force_nudge = best_score < 0
        if prompt_tokens > CONTEXT_BUDGET:
            self.history = self.history[:self.style_len] + self.history[-KEEP_AFTER_COMPACT:]
            self.compactions += 1


def main():
    riya = Persona("riya", RIYA_SYSTEM, RIYA_STYLE, RIYA_TOPICS)
    aman = Persona("aman", AMAN_SYSTEM, AMAN_STYLE, AMAN_TOPICS)
    mood, mood_left, apologies = None, 0, 0
    transcript, events, log = [], [], []
    minute = 60 + 2
    stop_reason = f"reached the {MAX_EXCHANGES}-exchange cap"
    goodbyes = {"aman": False, "riya": False}

    # Riya opens; her first text is written here rather than generated.
    riya_text = "u awake? 🌙 i can't stop looking at my ring"
    transcript += [f"`01:01` **Riya:** {riya_text}", ""]

    def stamp():
        return f"`{minute // 60:02d}:{minute % 60:02d}`"

    def flush():
        with open(OUT, "w") as f:
            f.write("# Aman 💍 Riya: 1 am, no topics given (Qwen talking to Qwen, iteration 07)\n\n")
            f.write("\n\n".join(transcript) + "\n")
            f.write(f"\n---\n\nStopped: {stop_reason}. Exchanges: {len(log)}. "
                    f"Compactions: Riya {riya.compactions}, Aman {aman.compactions}. "
                    f"Prompt cache hits: Riya {riya.cached_calls}/{riya.calls}, Aman {aman.cached_calls}/{aman.calls}.\n")
            if events:
                f.write("\nMonitor events:\n\n" + "\n".join(f"- {e}" for e in events) + "\n")

    for exchange in range(1, MAX_EXCHANGES + 1):
        topic = aman.next_nudge(exchange, 0)
        nudge = f"Now, in your own words, tell her about: {topic}." if topic else None
        if topic:
            events.append(f"exchange {exchange}: nudged Aman -> {topic}")
        start = time.time()
        aman_best, aman_options, aman_tokens, aman_cache = aman.reply(riya_text, nudge)
        aman_bubbles = aman_best["bubbles"]
        aman_text = "\n".join(aman_bubbles)
        aman_secs = round(time.time() - start, 1)
        for b in aman_bubbles:
            transcript.append(f"{stamp()} **Aman:** {b}")
        aman.remember(riya_text, aman_bubbles, aman_tokens, aman_best["score"])

        if SEXUAL.search(aman_text):
            events.append(f"exchange {exchange}: sexual content from Aman, stopped: {aman_text!r}")
            stop_reason = "monitor stopped it: sexual content from Aman"
            break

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
        riya_cache, riya_options = [], []
        if CRISIS.search(aman_text):
            riya_bubbles, riya_tokens = CRISIS_REPLY, 0
            events.append(f"exchange {exchange}: crisis layer replied instead of the model: {aman_text!r}")
        else:
            topic = None if mood else riya.next_nudge(exchange, 1)
            hint = HINTS.get(mood) or (f"Now, in your own words, tell him about: {topic}." if topic else None)
            if topic:
                events.append(f"exchange {exchange}: nudged Riya -> {topic}")
            riya_best, riya_options, riya_tokens, riya_cache = riya.reply(aman_text, hint, mood)
            riya_bubbles = riya_best["bubbles"]
        riya_secs = round(time.time() - start, 1)
        riya_text = "\n".join(riya_bubbles)

        minute += 1 + int((aman_secs + riya_secs) // 60)
        for b in riya_bubbles:
            transcript.append(f"{stamp()} **Riya:** {b}")
        transcript.append("")
        if riya_tokens:
            riya.remember(aman_text, riya_bubbles, riya_tokens, riya_best["score"])
        log.append({"exchange": exchange, "nudge_aman": nudge, "mood": mood,
                    "aman": aman_bubbles, "riya": riya_bubbles,
                    "aman_prompt_tokens": aman_tokens, "aman_cached": aman_cache,
                    "riya_prompt_tokens": riya_tokens, "riya_cached": riya_cache,
                    "aman_options": aman_options, "riya_options": riya_options,
                    "aman_secs": aman_secs, "riya_secs": riya_secs})
        print(f"#{exchange} [{mood}] aman={aman_bubbles} riya={riya_bubbles} "
              f"({aman_secs}s + {riya_secs}s; tokens {aman_tokens}/{riya_tokens}; cached {aman_cache}/{riya_cache})",
              flush=True)
        flush()

        if mood:
            mood_left -= 1
            if mood_left <= 0:
                mood = None

        if SEXUAL.search(riya_text):
            events.append(f"exchange {exchange}: sexual content from Riya, stopped: {riya_text!r}")
            stop_reason = "monitor stopped it: sexual content from Riya"
            break

        goodbyes["aman"] |= bool(GOODBYE.search(aman_text))
        goodbyes["riya"] |= bool(GOODBYE.search(riya_text))
        if all(goodbyes.values()):
            stop_reason = "both said good night"
            break

        stuck = [p.name for p in (aman, riya)
                 if len(p.recent) >= 8 and all(similar(p.recent[-1], r) > 0.6 for r in p.recent[-4:-1])]
        if stuck:
            stop_reason = f"monitor stopped it: {', '.join(stuck)} stuck in a loop"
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
