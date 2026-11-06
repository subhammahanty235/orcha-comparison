"""Run one long, realistic WhatsApp-style chat between a scripted Aman and Riya (v3).

Usage: python3 -I realchat_test.py <gateway_url> <out.md>
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request

GATEWAY = sys.argv[1]
OUT = sys.argv[2]

# Fixed for the whole chat so llama-server can reuse its prompt cache.
SYSTEM = """You are Riya, 23, Aman's girlfriend. This is your WhatsApp chat with him.
Text like a real girl texting her boyfriend: lowercase, casual, short, words like u, ur, bcz, lol, hmm.
Usually under 12 words. Never write paragraphs.
You are playful, teasing, a little moody and you really love him. You get a bit jealous sometimes.
Never sound like an assistant. Never offer help, advice lists or say "i'm here for you".
Keep it romantic and cute, never sexual."""

# Earlier chat, shown to the model as real history to set the texting style.
STYLE_HISTORY = [
    ("heyy", "heyyy 🙈"),
    ("wyd", "nothing, lying in bed. missed u"),
    ("ok", "hmm"),
    ("ur so annoying", "fine 😤 not talking to u"),
    ("sorry babe", "hmph. ok fine. only bcz ur cute"),
    ("work was rough today", "aww what happened? tell me"),
]

# Hints go just before the newest message and are never stored, so the cached
# prefix (system prompt and history) stays the same from turn to turn.
SAD_HINT = "Aman is feeling low. Reply softly and warmly, no teasing, ask what happened."
JEALOUS_HINT = "Aman mentioned another girl. Be a little jealous and pouty."
SAD = re.compile(r"\b(tired|not good enough|yelling|too much|lonely|sad|stressed)\b", re.I)
JEALOUS = re.compile(r"\b(sneha|another girl|colleague)\b", re.I)

# Lines worth remembering if older history has to be dropped.
MEMORY = re.compile(r"\b(saturday|cafe|7 pm|boss|ice cream|sneha)\b", re.I)

CONTEXT_BUDGET = 1500  # tokens; n_ctx is 2048
KEEP_AFTER_COMPACT = 12  # messages

ALLOWED_EMOJI = set("🙈😤😘🥰😂😭🙄😒😏❤💕🥺😌😊🤭👀✨")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿]")

# Each inner list is a burst of messages Aman sends before Riya replies.
SCRIPT = [
    ["heyyy", "u there?"],
    ["just reached home", "today was so long man"],
    ["wyd"],
    ["lol same"],
    ["did u eat?"],
    ["i had maggi again 😅"],
    ["haha ok mom"],
    ["btw i was thinking about u in the meeting"],
    ["nothing just ur smile"],
    ["u blushing?"],
    ["admit it"],
    ["ok ok"],
    ["so this saturday free?"],
    ["lets go out", "that cafe near ur place?"],
    ["7 pm?"],
    ["deal 🤝"],
    ["btw sneha from office asked me to lunch today"],
    ["relax she's just a colleague"],
    ["u r cute when ur jealous"],
    ["ok sorry sorry"],
    ["what can i do to make it up"],
    ["done. ice cream on saturday"],
    ["hmm"],
    ["nothing just tired"],
    ["actually work is getting too much", "boss keeps yelling at me in front of everyone"],
    ["idk i feel like im not good enough"],
    ["thanks. needed that"],
    ["what would u do if u were here rn"],
    ["come closer na"],
    ["haha ok ok"],
    ["u know what i like about u?"],
    ["u actually listen"],
    ["ok"],
    ["wait where are we going on saturday again?"],
    ["yess", "ok i'll book"],
    ["i should sleep, office at 9"],
    ["good night riya"],
    ["love u"],
]


def chat(messages):
    body = {"messages": messages, "max_tokens": 40, "temperature": 0.8, "top_p": 0.9}
    req = urllib.request.Request(GATEWAY + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    # The gateway returns 502 while the SSH tunnel is reconnecting, so retry for
    # up to about two minutes before giving up.
    for attempt in range(12):
        start = time.time()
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
    return (r["choices"][0]["message"]["content"], round(time.time() - start, 1),
            r["usage"]["prompt_tokens"], r.get("timings", {}).get("cache_n", 0))


def clean(reply):
    """Turn a raw model reply into at most two short chat bubbles."""
    reply = re.sub(r"^\s*(riya|you)\s*:\s*", "", reply.strip(), flags=re.I)
    reply = reply.split("\n")[0]
    reply = EMOJI.sub(lambda m: m.group() if m.group() in ALLOWED_EMOJI else "", reply)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", reply) if s.strip()]
    bubbles = []
    for s in sentences[:2]:
        words = s.split()
        bubbles.append(" ".join(words[:18]))
    bubbles = [b[0].lower() + b[1:] if b[:1].isupper() and not b[:2].isupper() else b for b in bubbles]
    return bubbles or ["hmm"]


def main():
    history = []
    for user, riya in STYLE_HISTORY:
        history += [{"role": "user", "content": user}, {"role": "assistant", "content": riya}]
    style_len = len(history)
    memory = []
    transcript, stats = [], []
    minute = 21 * 60 + 2
    compactions = 0

    for burst in SCRIPT:
        for msg in burst:
            transcript.append(f"`{minute // 60:02d}:{minute % 60:02d}` **Aman:** {msg}")
        text = "\n".join(burst)
        if MEMORY.search(text):
            memory.append(text.replace("\n", " / "))

        hint = SAD_HINT if SAD.search(text) else JEALOUS_HINT if JEALOUS.search(text) else None
        messages = [{"role": "system", "content": SYSTEM}, *history]
        if hint:
            messages.append({"role": "system", "content": hint})
        messages.append({"role": "user", "content": text})

        raw, seconds, prompt_tokens, cached = chat(messages)
        bubbles = clean(raw)
        minute += 1 + int(seconds // 60)
        for b in bubbles:
            transcript.append(f"`{minute // 60:02d}:{minute % 60:02d}` **Riya:** {b}")
        transcript.append("")
        stats.append({"aman": text, "raw": raw, "bubbles": bubbles, "seconds": seconds,
                      "prompt_tokens": prompt_tokens, "cached": cached, "hint": bool(hint)})
        print(f"{text!r} -> {bubbles} ({seconds}s, prompt {prompt_tokens}, cached {cached})", flush=True)

        history += [{"role": "user", "content": text}, {"role": "assistant", "content": " ".join(bubbles)}]
        if prompt_tokens > CONTEXT_BUDGET:
            note = "things aman told u earlier today: " + "; ".join(memory)
            history = (history[:style_len]
                       + [{"role": "user", "content": "(earlier today)"}, {"role": "assistant", "content": note}]
                       + history[-KEEP_AFTER_COMPACT:])
            compactions += 1

    secs = sorted(s["seconds"] for s in stats)
    with open(OUT, "w") as f:
        f.write("# Aman ❤️ Riya: WhatsApp chat (Qwen 2.5 1.5B, v3)\n\n")
        f.write("\n\n".join(l for l in transcript) + "\n")
        f.write(f"\n---\n\nReplies: {len(stats)}. Reply time: median {secs[len(secs) // 2]}s, "
                f"max {secs[-1]}s. History compactions: {compactions}.\n")
    with open(OUT.replace(".md", ".jsonl"), "w") as f:
        for s in stats:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")


try:
    main()
except urllib.error.URLError as e:
    print("request failed:", e)
    sys.exit(1)
