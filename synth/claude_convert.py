"""Convert writer-agent chats (data/synth/claude/raw/<id>.txt) to training JSONL and check them.

Raw format (one line per message, written by a writer agent from its card):
    U: <his message>                user turn (several U lines in a row = one double text)
    A: <her message>                her reply (several A lines in a row = bubbles of one reply)
    T: <day> <HH:MM>                clock jump (e.g. "T: fri 13:10"); the clock otherwise moves
                                    0-4 minutes per exchange by itself
    N: <occasion>[ | <memory>]      app note before an unprompted message of hers
                                    (morning, check_in, follow_up | <event>, memory | <memory>,
                                    break, back, wind_down, goodnight, birthday)
Lines starting with # are ignored.

The converter adds the persona config, the context block before every reply
(time, dates in the app's format relative to the current day, facts), the
exact app note texts (read from the app's background.go) and runs the checks.

Usage:
  .venv/bin/python synth/claude_convert.py --check cl-0001 cl-0002   # check only, print problems
  .venv/bin/python synth/claude_convert.py --build                   # check all, write data/synth/long-claude.jsonl
"""
import argparse
import collections
import datetime as dt
import json
import pathlib
import random
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
CDIR = ROOT / "data" / "synth" / "claude"
RAW = CDIR / "raw"
OUT = ROOT / "data" / "synth" / "long-claude.jsonl"
BG = ROOT.parent / "orcha-companion" / "backend" / "internal" / "conversation" / "background.go"
sys.path.insert(0, str(ROOT / "data"))
import build  # noqa: E402

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
BANNED = re.compile(r"real person|\bi.?a?m (a )?(real )?(human|girl|person)\b|not an? (ai|app|bot)\b|openai|chatgpt|"
                    r"\bgpt\b|qwen|claude|anthropic|llama|gemini|language model|chatbot", re.I)
CALL = re.compile(r"video ?call|\bcall (me|u)\b (at|after|when|tonight|later|in|before|once|jab|kal)\b|"
                  r"\b(tumhe|tumko|tujhe|mujhe) call\b|\b(on|pe) (a )?call (later|tonight|baad|raat)|call pe baat|"
                  r"let'?s (do a )?call\b|phone pe baat", re.I)
META = re.compile(r"(our|little|this|the) story\b|text-?hug|in this chat|\bfictional\b|\broleplay\b|"
                  r"\bsimulat", re.I)


def load_notes():
    src = BG.read_text()
    suffix = "".join(re.findall(r"`([^`]*)`", src.split("const noteSuffix =", 1)[1].split("\n\n", 1)[0]))
    block = src.split("var occasionNotes = map[string]string{", 1)[1].split("\n}", 1)[0]
    notes = {}
    for key, body in re.findall(r'"(\w+)":\s*((?:`[^`]*`\s*\+?\s*)+),', block):
        notes[key] = "".join(re.findall(r"`([^`]*)`", body)) + suffix
    return notes


def part_of_day(h):
    return ("late night" if h < 5 else "early morning" if h < 8 else "morning" if h < 12 else
            "afternoon" if h < 17 else "evening" if h < 21 else "night")


def when(today, event):
    d = (event - today).days
    s = f"{DAYS[event.weekday()]} {event.day} {event.strftime('%b').lower()}"
    if not -3 <= d <= 7:
        return None
    return ("today" if d == 0 else f"tomorrow ({s})" if d == 1 else f"yesterday ({s})" if d == -1 else
            f"{-d} days ago ({s})" if d < 0 else f"in {d} days ({s})")


def persona_line(c):
    p = c["persona"]
    s = (f"name: {p['name']} | age: {p['age']} | nature: {p['nature']} | language: {p['language']} | "
         f"pet_name: {p['pet_name']} | user_name: {p['user_name']}")
    return s + (" | relationship: friends only" if p["friends_only"] else "")


def convert(card, raw, notes):
    """Returns (conversation, problems)."""
    probs = []
    day, date_s, hm = card["start"].split()
    date = dt.date.fromisoformat(date_s)
    clock = dt.datetime.combine(date, dt.time(int(hm[:2]), int(hm[3:])))
    rng = random.Random(card["id"])
    event = dt.date.fromisoformat(card["dates"]["date"]) if card.get("dates") else None
    msgs = [{"role": "system", "content": persona_line(card)}]
    lines = [l.rstrip() for l in raw.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    for n, line in enumerate(lines, 1):
        m = re.match(r"^([UATN]):\s?(.*)$", line)
        if not m or not m.group(2).strip():
            probs.append(f"line {n}: not U:/A:/T:/N: or empty: {line[:60]!r}")
            continue
        k, body = m.group(1), m.group(2).strip()
        if k == "T":
            t = re.match(r"^(mon|tue|wed|thu|fri|sat|sun) (\d\d):(\d\d)$", body)
            if not t:
                probs.append(f"line {n}: bad T line {body!r}")
                continue
            target = dt.time(int(t.group(2)), int(t.group(3)))
            new = dt.datetime.combine(clock.date(), target)
            # The clock moves on by itself; a jump to a time it has just passed (same day,
            # up to 45 min) means "now", not next week.
            if DAYS[new.weekday()] == t.group(1) and dt.timedelta(0) < clock - new <= dt.timedelta(minutes=45):
                new = clock
            while DAYS[new.weekday()] != t.group(1) or new < clock:
                new += dt.timedelta(days=1)
                if (new - clock).days > 7:
                    break
            if (new - clock).days > 3:
                probs.append(f"line {n}: T jumps more than 3 days ({body})")
            clock = new
        elif k == "N":
            occ, _, mem = body.partition("|")
            occ, mem = occ.strip(), mem.strip()
            if occ not in notes:
                probs.append(f"line {n}: unknown note {occ!r}")
                continue
            text = notes[occ]
            if "%s" in text:
                if not mem:
                    probs.append(f"line {n}: note {occ} needs '| <text>'")
                text = text.replace("%s", mem)
            if msgs[-1]["role"] == "user":
                probs.append(f"line {n}: app note right after a user message")
            msgs.append({"role": "user", "content": text})
        elif k == "U":
            if msgs[-1]["role"] == "user":
                msgs[-1]["content"] += "\n" + body
            else:
                msgs.append({"role": "user", "content": body})
        elif k == "A":
            if msgs[-1]["role"] == "assistant":
                msgs[-1]["content"] += "\n" + body
                continue
            if msgs[-1]["role"] != "user":
                probs.append(f"line {n}: her reply without a user message before it")
                continue
            h = clock.hour
            block = [f"time: {DAYS[clock.weekday()]} {h:02d}:{clock.minute:02d}, {part_of_day(h)}"]
            if event and (w := when(clock.date(), event)):
                block.append(f"dates: {w} - {card['dates']['note']}")
            if card.get("facts"):
                block.append("facts: " + "; ".join(card["facts"]))
            msgs.append({"role": "system", "content": "\n".join(block)})
            msgs.append({"role": "assistant", "content": body})
            clock += dt.timedelta(minutes=rng.choice([0, 1, 1, 2, 2, 2, 3, 3, 4]))
    tags = ["long", "claude", card["persona"]["language"]] + (["friends_only"] if card["persona"]["friends_only"] else [])
    conv = {"meta": {"id": card["id"], "kind": card["kind"], "title": card["arc"][:60], "tags": tags},
            "messages": msgs}
    return conv, probs


def words(s, n):
    w = re.findall(r"[a-z']+", s.lower())
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def check_chat(conv, banned):
    probs = []
    try:
        build.check(conv, conv["meta"]["id"], banned)
    except AssertionError as e:
        probs.append(str(e))
    msgs = conv["messages"]
    talk = [m for m in msgs if m["role"] in ("user", "assistant")]
    if not 96 <= len(talk) <= 150:
        probs.append(f"{len(talk)} user+assistant messages (need ~100-130)")
    support = conv["meta"]["kind"] == "support"
    seen = []
    for m in msgs:
        if m["role"] != "assistant":
            continue
        r = m["content"]
        if len(r.split("\n")) > (3 if support else 2):
            probs.append(f"too many bubbles: {r[:60]!r}")
        if len(EMOJI.findall(r)) > 1:
            probs.append(f"more than one emoji: {r[:60]!r}")
        if ";" in r or re.search(r"\byou(r|'re)?\b", r, re.I):
            probs.append(f"';' or 'you' (use u/ur): {r[:60]!r}")
        if BANNED.search(r):
            probs.append(f"banned phrase: {r[:60]!r}")
        if CALL.search(r):
            probs.append(f"phone/video call between them (app is text only): {r[:60]!r}")
        if META.search(r):
            probs.append(f"talks about the chat as fiction: {r[:60]!r}")
        g = words(r, 5)
        if any(g & s for s in seen):
            probs.append(f"repeats a 5-word phrase of hers: {r[:60]!r}")
        seen.append(g)
    return probs


def corpus_checks(convs):
    probs = []
    reply_ids = collections.defaultdict(set)
    user_ids = collections.defaultdict(set)
    gram_ids = collections.defaultdict(set)
    for c in convs:
        for m in c["messages"]:
            t = " ".join(m["content"].lower().split())
            if m["role"] == "assistant":
                if len(t.split()) > 3:
                    reply_ids[t].add(c["meta"]["id"])
                for g in words(t, 6):
                    gram_ids[g].add(c["meta"]["id"])
            elif m["role"] == "user" and not t.startswith("[app note") and len(t.split()) > 3:
                user_ids[t].add(c["meta"]["id"])
    for t, ids in reply_ids.items():
        if len(ids) > 1:
            probs.append(f"reply in {len(ids)} chats {sorted(ids)[:4]}: {t[:60]!r}")
    for t, ids in user_ids.items():
        if len(ids) > 1:
            probs.append(f"user line in {len(ids)} chats {sorted(ids)[:4]}: {t[:60]!r}")
    for g, ids in gram_ids.items():
        if len(ids) > 3:
            probs.append(f"6-word phrase in {len(ids)} chats {sorted(ids)[:4]}: {' '.join(g)!r}")
    return probs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", nargs="*", help="chat ids to check (default: all raw files)")
    ap.add_argument("--build", action="store_true", help="write data/synth/long-claude.jsonl")
    args = ap.parse_args()
    cards = {json.loads(l)["id"]: json.loads(l) for l in (CDIR / "cards.jsonl").read_text().splitlines() if l.strip()}
    notes = load_notes()
    banned = build.eval_messages()
    ids = args.check or sorted(p.stem for p in RAW.glob("cl-*.txt"))
    convs, bad = [], 0
    for cid in ids:
        p = RAW / f"{cid}.txt"
        if not p.exists():
            print(f"{cid}: no raw file")
            bad += 1
            continue
        conv, probs = convert(cards[cid], p.read_text(), notes)
        probs += check_chat(conv, banned)
        n = sum(m["role"] == "assistant" for m in conv["messages"])
        print(f"{cid}: {n} replies, {'OK' if not probs else f'{len(probs)} problems'}")
        for q in probs[:15]:
            print(f"   - {q}")
        if probs:
            bad += 1
        else:
            convs.append(conv)
    # Corpus-level checks always run over every raw file, so a writer sees reuse of other chats too.
    all_convs = []
    for p in sorted(RAW.glob("cl-*.txt")):
        conv, probs = convert(cards[p.stem], p.read_text(), notes)
        all_convs.append(conv)
    cp = corpus_checks(all_convs)
    mine = set(ids)
    cp_mine = [q for q in cp if any(i in q for i in mine)] if args.check else cp
    if cp_mine:
        print("across chats:")
        for q in cp_mine[:30]:
            print(f"   - {q}")
    if args.build:
        with open(OUT, "w") as f:
            for c in convs:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        print(f"wrote {len(convs)} passing chats to {OUT.relative_to(ROOT)} ({bad} failing, {len(cp)} cross-chat issues)")
    sys.exit(1 if bad or cp_mine else 0)


if __name__ == "__main__":
    main()
