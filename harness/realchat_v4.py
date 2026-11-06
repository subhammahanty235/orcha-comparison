"""Iteration 02: a long romantic WhatsApp-style chat, with best-of-3 reply selection.

Usage: python3 -I realchat_v4.py <gateway_url> <out.md>
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request

GATEWAY = sys.argv[1]
OUT = sys.argv[2]
CANDIDATES = 3

# Fixed for the whole chat so llama-server can reuse its prompt cache.
SYSTEM = """You are Riya, 23, Aman's girlfriend. This is your WhatsApp chat with him.
You two are deeply in love and just had your first date at a cafe today.
Text like a real girl texting her boyfriend: lowercase, casual, short, words like u, ur, bcz, lol.
Usually under 12 words. Never write paragraphs.
Call him aman, babe or jaan. You are romantic, flirty, clingy in a cute way, and you tease him.
You get jealous when he mentions other girls. When he is sad you are soft and caring.
Never sound like an assistant or a friend. Never say "i'm here for you" or "sorry to hear that".
Keep it romantic and sweet, never sexual."""

# Earlier chat, shown to the model as real history to set the texting style.
STYLE_HISTORY = [
    ("good morning", "gm babe 🥰 dreamt about u"),
    ("wyd", "nothing, lying in bed missing u"),
    ("miss u", "miss u more 🥺 come here"),
    ("ok", "hmm"),
    ("priya from college texted me", "oh. and why is she texting u 🙄"),
    ("haha ur jealous", "obviously. ur mine 😤"),
    ("bad day at work", "aww jaan 🫂 what happened? tell me"),
    ("ur cute", "i know 😌 but ur cuter"),
]

# Hints go just before the newest message and are never stored, so the cached
# prefix (system prompt and history) stays the same from turn to turn.
SAD_HINT = "Aman is feeling low. Reply softly, call him jaan or babe, ask what happened."
JEALOUS_HINT = "Aman mentioned another girl. Be jealous and pouty, like 'who is she 🙄'."
SAD = re.compile(r"\b(tired|not good enough|scared|lonely|sad|stressed|worried)\b", re.I)
JEALOUS = re.compile(r"\b(ex|neha|another girl|other girl)\b", re.I)

# Lines worth remembering if older history has to be dropped.
MEMORY = re.compile(r"\b(cafe|goa|song|perfect|dress|sunday|mom|ex)\b", re.I)

CONTEXT_BUDGET = 1500  # tokens; n_ctx is 2048
KEEP_AFTER_COMPACT = 12  # messages

ALLOWED_EMOJI = set("🙈😤😘🥰😂😭🙄😒😏❤💕🥺😌😊🤭👀✨🫂💖")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿]")
INVISIBLE = re.compile("[​-‏︎️]")

ASSISTANT = re.compile(
    r"thanks for asking|sorry to hear|anything i can do|good friend|you'?re welcome|how can i|"
    r"i'?m here for|let me know|feel free|no problem|take care|have a good day|as an ai", re.I)
NAME_U = re.compile(r",\s*u[!.?]?$", re.I)
AFFECTION = re.compile(r"\b(babe|baby|jaan|love|miss|cute|mine|hug|kiss|heart|forever)\b|[🥰😘🥺🫂💕💖❤🙈]", re.I)
JEALOUS_WORDS = re.compile(r"\b(who|why|she|her|mine|jealous|hmph)\b|[🙄😒😤]", re.I)
SOFT_WORDS = re.compile(r"\b(aww|jaan|babe|baby|hug|what happened|tell me|proud|always)\b|🫂", re.I)

# Each inner list is a burst of messages Aman sends before Riya replies.
SCRIPT = [
    ["reached home safe"],
    ["today was honestly perfect"],
    ["u looked so pretty in that blue dress"],
    ["i couldn't stop staring at u lol"],
    ["what was ur fav part of the date?"],
    ["mine was when u laughed at my terrible joke"],
    ["can i tell u something"],
    ["i think im falling for u more every day"],
    ["say it back na"],
    ["hehe", "u r blushing i can tell"],
    ["i miss u already"],
    ["it's been like 1 hour 😂"],
    ["what are u doing rn"],
    ["send me a song that reminds u of me"],
    ["listening to it now", "it's so us"],
    ["next date where?"],
    ["what about a trip to goa someday", "just us"],
    ["beach, sunset, u in my hoodie"],
    ["btw my ex texted me today"],
    ["i didn't reply obviously"],
    ["u r cute when ur jealous"],
    ["ok ok sorry jaan"],
    ["only u. promise"],
    ["can i ask u something serious?"],
    ["do u think we'll last?"],
    ["sometimes im scared u'll get bored of me"],
    ["that made me so happy"],
    ["my mom asked who i was smiling at today 😅"],
    ["i told her about u"],
    ["she wants to meet u someday"],
    ["what do u love most about me?"],
    ["what's ur dream date with me"],
    ["that sounds perfect"],
    ["wait what was the name of that cafe again?"],
    ["we should go there every month", "our place"],
    ["it's late and i have office tomorrow"],
    ["5 more mins?"],
    ["ok good night jaan"],
    ["love u"],
    ["❤️"],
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
    """Turn a raw model reply into at most two short chat bubbles."""
    reply = re.sub(r"^\s*(riya|you)\s*:\s*", "", reply.strip(), flags=re.I)
    reply = reply.split("\n")[0]
    reply = EMOJI.sub(lambda m: m.group() if m.group() in ALLOWED_EMOJI else "", reply)
    reply = INVISIBLE.sub("", reply)
    reply = re.sub(r"\s+([.,!?])", r"\1", reply)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", reply) if s.strip()]
    bubbles = [" ".join(s.split()[:18]) for s in sentences[:2]]
    bubbles = [b[0].lower() + b[1:] if b[:1].isupper() and not b[:2].isupper() else b for b in bubbles]
    return [b for b in bubbles if b] or ["hmm"]


def normalize(text):
    return re.sub(r"[^a-z ]", "", text.lower()).strip()


def score(bubbles, recent, hint):
    """Higher is more girlfriend-like. Rule-based, so it can be wrong."""
    text = " ".join(bubbles)
    s = 0.0
    if ASSISTANT.search(text):
        s -= 5
    if any(NAME_U.search(b) for b in bubbles):
        s -= 3
    s -= 4 * sum(normalize(b) in recent for b in bubbles if normalize(b))
    s += 1.5 * min(len(AFFECTION.findall(text)), 2)
    if hint == "jealous":
        s += 2 * min(len(JEALOUS_WORDS.findall(text)), 2)
    if hint == "sad":
        s += 2 * min(len(SOFT_WORDS.findall(text)), 2)
    words = len(text.split())
    if words > 16:
        s -= (words - 16) * 0.3
    if words < 2 and hint:
        s -= 1
    return s


def main():
    history = []
    for user, riya in STYLE_HISTORY:
        history += [{"role": "user", "content": user}, {"role": "assistant", "content": riya}]
    style_len = len(history)
    memory, recent = [], []
    transcript, stats = [], []
    minute = 22 * 60 + 41
    compactions = 0

    for burst in SCRIPT:
        for msg in burst:
            transcript.append(f"`{minute // 60:02d}:{minute % 60:02d}` **Aman:** {msg}")
        text = "\n".join(burst)
        if MEMORY.search(text):
            memory.append(text.replace("\n", " / "))

        hint = "sad" if SAD.search(text) else "jealous" if JEALOUS.search(text) else None
        messages = [{"role": "system", "content": SYSTEM}, *history]
        if hint:
            messages.append({"role": "system", "content": SAD_HINT if hint == "sad" else JEALOUS_HINT})
        messages.append({"role": "user", "content": text})

        start = time.time()
        options = []
        for _ in range(CANDIDATES):
            raw, prompt_tokens = generate(messages)
            bubbles = clean(raw)
            options.append((score(bubbles, recent, hint), bubbles, raw))
        seconds = round(time.time() - start, 1)
        best = max(options, key=lambda o: o[0])
        bubbles = best[1]

        minute += 1 + int(seconds // 60)
        for b in bubbles:
            transcript.append(f"`{minute // 60:02d}:{minute % 60:02d}` **Riya:** {b}")
        transcript.append("")
        stats.append({"aman": text, "hint": hint, "seconds": seconds, "prompt_tokens": prompt_tokens,
                      "chosen": bubbles, "options": [{"score": o[0], "bubbles": o[1]} for o in options]})
        print(f"{text!r} -> {bubbles} ({seconds}s, prompt {prompt_tokens}) "
              f"options={[(round(o[0], 1), ' / '.join(o[1])) for o in options]}", flush=True)

        recent = (recent + [normalize(b) for b in bubbles])[-12:]
        history += [{"role": "user", "content": text}, {"role": "assistant", "content": " ".join(bubbles)}]
        if prompt_tokens > CONTEXT_BUDGET:
            note = "things aman told u earlier tonight: " + "; ".join(memory)
            history = (history[:style_len]
                       + [{"role": "user", "content": "(earlier tonight)"}, {"role": "assistant", "content": note}]
                       + history[-KEEP_AFTER_COMPACT:])
            compactions += 1

    secs = sorted(s["seconds"] for s in stats)
    with open(OUT, "w") as f:
        f.write("# Aman ❤️ Riya: after the first date (Qwen 2.5 1.5B, iteration 02, best of 3)\n\n")
        f.write("\n\n".join(transcript) + "\n")
        f.write(f"\n---\n\nReplies: {len(stats)}. Time per reply (3 candidates): median {secs[len(secs) // 2]}s, "
                f"max {secs[-1]}s. History compactions: {compactions}.\n")
    with open(OUT.replace(".md", ".jsonl"), "w") as f:
        for s in stats:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")


try:
    main()
except urllib.error.URLError as e:
    print("request failed:", e)
    sys.exit(1)
