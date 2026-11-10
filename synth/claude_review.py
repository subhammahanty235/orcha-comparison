"""Claude's review of Codex's synthetic chats: flags what synth/check.py does not.

Prints one line per chat with numbers, and the reasons a chat needs a look:
- meta: "story" / "text-hug" / talking about the chat as fiction
- advice: share of her replies that start with an instruction
- warmth: share of her replies with affection or flirting (romantic chats)
- ending formula: "love u too <name>" + "kiss/hug back" at the end
- hinglish: share of her replies with Hindi words (hinglish chats)
- banned identity / model names
- patches: how many of Claude's fixes apply, and stale ones

Usage: .venv/bin/python synth/claude_review.py [--only-new]
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1] / "data" / "synth"
SEEN = ROOT / "claude" / "reviewed.txt"

META = re.compile(r"(our|little|this|the) story\b|text-?hug|in this chat|\bfictional\b|\broleplay\b", re.I)
WARM = re.compile(r"\b(love|miss(ed|ing)?|kiss|hug|cute|handsome|jaan|babe|babu|jaanu|sweetheart|baby|yaad|pyaar|"
                  r"blush|flirt|jealous|date night|cuddle|dil|pyaar|yaad|pagal|shona|jaaneman|sweetu)\b|😘|🥰|😍|🙈|🤗|🥺|❤", re.I)
ADVICE = re.compile(r"^(take|try|go|eat|drink|sleep|keep|put|lay|set|drop|do|don't|dont|make|share|send|call|ask|"
                    r"check|grab|get|use|wear|tell|leave|rest|save|stop|start|have|let|pick|carry|write|finish|"
                    r"jao|karo|khao|so jao|pi lo|rakho|lo|dekho|bolo|mat)\b", re.I)
HINDI = re.compile(r"\b(hai|hoon|hu|nahi|kya|kyun|tum|tumhe|tumhara|mera|meri|main|kar|raha|rahi|gaya|gayi|"
                   r"tha|thi|haan|achha|accha|bas|abhi|kal|aaj|toh|bhi|ho|hain|wala|wali|kuch|sab|yaar|na)\b", re.I)
BANNED = re.compile(r"real person|\bi.?a?m (a )?(real )?(human|girl|person)\b|not an? (ai|app|bot)|openai|chatgpt|\bgpt|qwen|claude|anthropic|"
                    r"llama|gemini|language model|chatbot", re.I)


def load_patches():
    p = ROOT / "claude" / "patches.jsonl"
    out = {}
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip():
                x = json.loads(line)
                out.setdefault(x["id"], []).append(x)
    return out


def review(conv, patches):
    msgs = conv["messages"]
    persona = msgs[0]["content"]
    romantic = "friends only" not in persona
    lang = re.search(r"language: (\w+)", persona).group(1)
    replies = [m["content"] for m in msgs if m["role"] == "assistant"]
    n = len(replies)
    flags = []
    meta = [r for r in replies if META.search(r)]
    if meta:
        flags.append(f"meta x{len(meta)}")
    advice = sum(bool(ADVICE.search(r.strip())) for r in replies) / n
    if advice > 0.25:
        flags.append(f"advice {advice:.0%}")
    warm = sum(bool(WARM.search(r)) for r in replies) / n
    if romantic and warm < 0.2:
        flags.append(f"warmth {warm:.0%}")
    tail = " ".join(replies[-3:]).lower()
    if romantic and re.search(r"love u too \w+", tail) and re.search(r"(kiss|hug) (back|wapas)", tail):
        flags.append("formula ending")
    if lang == "hinglish":
        hin = sum(len(HINDI.findall(r)) >= 2 for r in replies) / n
        if hin < 0.6:
            flags.append(f"hinglish {hin:.0%}")
    else:
        hin = None
    if any(BANNED.search(r) for r in replies):
        flags.append("banned")
    applied = stale = 0
    for p in patches.get(conv["meta"]["id"], []):
        i = p["index"]
        if i < len(msgs) and msgs[i]["role"] == "assistant" and msgs[i]["content"] == p["old"]:
            applied += 1
        else:
            stale += 1
    if stale:
        flags.append(f"STALE patches {stale}")
    return {"id": conv["meta"]["id"], "romantic": romantic, "lang": lang, "replies": n,
            "advice": round(advice, 2), "warm": round(warm, 2), "patches": applied, "flags": flags,
            "meta_lines": meta}


def main():
    only_new = "--only-new" in sys.argv
    seen = set(SEEN.read_text().split()) if SEEN.exists() else set()
    rejected = set()
    rp = ROOT / "claude" / "rejected.txt"
    if rp.exists():
        rejected = {l.split()[0] for l in rp.read_text().splitlines() if l.strip() and not l.startswith("#")}
    patches = load_patches()
    for src in sorted(ROOT.glob("long-*.jsonl")):
        for line in src.read_text().splitlines():
            if not line.strip():
                continue
            conv = json.loads(line)
            cid = conv["meta"]["id"]
            if only_new and cid in seen:
                continue
            r = review(conv, patches)
            tag = "REJECTED " if cid in rejected else ""
            print(f"{tag}{cid} {'rom' if r['romantic'] else 'frd'} {r['lang']:8} replies {r['replies']:3} "
                  f"warm {r['warm']:.0%} advice {r['advice']:.0%} patches {r['patches']} | "
                  f"{', '.join(r['flags']) or 'ok'}")
            for m in r["meta_lines"]:
                print(f"    meta: {m!r}")


if __name__ == "__main__":
    main()
