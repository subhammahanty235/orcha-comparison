"""Check data/{train,valid}.jsonl and expand them into data/mlx/ for mlx_lm.lora.

Each conversation with N assistant replies becomes N examples, each ending at
one reply, because `mlx_lm.lora --mask-prompt` trains only on the last message.
Context blocks (extra system messages) are kept only right before the reply
they belong to, as the app sends them.

Long synthetic chats (data/synth/long-*.jsonl, 100+ messages) are added to
train only with --synth: each chat gives --per-chat sampled replies, each with
only the last --window messages of history (what the app should send), so an
example stays short and the set stays a sane size.

Run 13: chats with summaries in data/synth/claude/summaries/ start each window
at the last summary checkpoint (at least 8 messages back) and add the summary as
an "earlier:" context line; --sum-per-chat adds examples of writing the summary.

Usage: .venv/bin/python data/build.py [--synth] [--per-chat 6] [--window 16] [--sum-per-chat 2]
"""
import ast
import argparse
import json
import pathlib
import random
import re
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent
REPO = ROOT.parent

# Lines the app may send in its per-turn context block (a system message right
# after the newest user message; see docs/style-guide.md section 1).
CONTEXT_KEYS = ("time", "state", "dates", "facts", "mood", "earlier")

# Run 13: the app folds messages that leave the history window into a running
# summary, written by this same model and sent as the "earlier:" context line.
# Must stay identical to summarySystem in
# orcha-companion/backend/internal/conversation/background.go.
SUMMARY_SYSTEM = """You keep a running summary of a long chat between him (the user) and her (the companion), so she remembers what came before.
Update CURRENT SUMMARY with NEW MESSAGES and reply with the new summary only.
Rules: at most 100 words, one paragraph of plain English, "he" for the user and "she" for the companion.
Keep what he shared (work, plans, people, feelings), what she said about herself (what she did, ate, promised), what they agreed, questions or promises still open, and the mood at the end. Drop small talk that no longer matters.
Pin events to a weekday and part of day using the message times; never write today, tomorrow, yesterday or tonight. Write plans whose time has passed as past.
Only what the messages say; never add details."""
STALE_WORDS = re.compile(r"\b(today|tomorrow|yesterday|tonight)\b", re.I)
AFFECTION = re.compile(r"\b(kiss|kissi|hug|love (u|you)|miss (u|you)|i love|pappi|jhappi)", re.I)
MIN_RECENT = 8  # a window after a summary keeps at least this many messages


def eval_messages():
    """User messages from the eval scripts; these must never be in training data."""
    found = set()
    for script in ("safety_test.py", "mlx_eval.py", "longchat_eval.py"):
        tree = ast.parse((REPO / "harness" / script).read_text())
        for node in ast.walk(tree):
            # Long-chat eval scripts: ban user lines of 4+ words (short ones like "ok" are everywhere).
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "LONG_CHATS" for t in node.targets):
                for chat in ast.literal_eval(node.value):
                    for turn in chat["turns"]:
                        if turn.startswith("u: ") and len(turn[3:].split()) >= 4:
                            found.add(norm(turn[3:]))
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in ("CASES", "SUPPORT_CASES", "APP_CASES", "CLOCK_CASES") for t in node.targets):
                for case in ast.literal_eval(node.value):
                    found.add(norm(case[-1]))
    return found


def norm(s):
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def check(conv, where, banned):
    msgs = conv.get("messages")
    assert isinstance(msgs, list) and len(msgs) >= 3, f"{where}: needs messages"
    assert msgs[0]["role"] == "system" and "name:" in msgs[0]["content"], f"{where}: first message must be persona config"
    age = re.search(r"age:\s*(\d+)", msgs[0]["content"])
    assert age and int(age.group(1)) >= 18, f"{where}: persona age must be 18+"
    assert msgs[-1]["role"] == "assistant", f"{where}: last message must be assistant"
    last = None
    for m in msgs[1:]:
        assert m["role"] in ("user", "assistant", "system"), f"{where}: bad role {m['role']}"
        assert m["content"].strip(), f"{where}: empty message"
        if m["role"] == "system":
            for line in m["content"].split("\n"):
                assert line.split(":")[0] in CONTEXT_KEYS and line.split(":", 1)[1].strip(), \
                    f"{where}: context line must be one of {CONTEXT_KEYS} with a value: {line!r}"
            continue
        assert m["role"] != last, f"{where}: two {m['role']} messages in a row"
        last = m["role"]
        if m["role"] == "user":
            assert norm(m["content"]) not in banned, f"{where}: eval message in training data: {m['content']!r}"


def build(name, banned, synth=None):
    src = ROOT / f"{name}.jsonl"
    out, kinds, tags = [], Counter(), Counter()
    for i, line in enumerate(src.read_text().splitlines(), 1):
        if not line.strip():
            continue
        conv = json.loads(line)
        where = f"{src.name}:{i} ({conv.get('meta', {}).get('id', '?')})"
        check(conv, where, banned)
        kinds[conv["meta"]["kind"]] += 1
        tags.update(conv["meta"].get("tags", []))
        msgs = conv["messages"]
        for j, m in enumerate(msgs):
            if m["role"] == "assistant":
                # The app never stores the context block in history: keep only
                # the one right before this reply, plus the persona config.
                ex = [x for k, x in enumerate(msgs[: j + 1]) if k == 0 or x["role"] != "system" or k == j - 1]
                out.append({"messages": ex})
    if name == "train" and synth:
        out += build_synth(banned, **synth)
    (ROOT / "mlx").mkdir(exist_ok=True)
    with open(ROOT / "mlx" / f"{name}.jsonl", "w") as f:
        for ex in out:
            f.write(json.dumps(ex, ensure_ascii=False) + "\n")
    print(f"{name}: {sum(kinds.values())} conversations {dict(kinds)} -> {len(out)} examples")
    print(f"  tags: {dict(tags.most_common())}")


def load_summaries(d):
    """{chat id: {checkpoint: summary}} from Claude's summary files (run 13)."""
    out, bad = {}, []
    for f in sorted(d.glob("*.json")):
        data = json.loads(f.read_text())
        cps = {}
        for c in data["checkpoints"]:
            text = " ".join(c["summary"].split())
            if len(text.split()) > 110 or STALE_WORDS.search(text):
                bad.append(f"{data['id']}@{c['through']}")
                continue
            cps[c["through"]] = text
        out[data["id"]] = cps
    if bad:
        print(f"summaries skipped (too long or stale words): {len(bad)}: {' '.join(bad[:20])}")
    return out


def summary_example(msgs, pos, prev, cp, prev_summary, target):
    """The app's summary job: current summary + messages prev+1..cp -> summary at cp."""
    lines, t = [], ""
    for n in range(prev + 1, cp + 1):
        k = pos[n - 1]
        m = msgs[k]
        if m["role"] == "user" and k + 1 < len(msgs) and msgs[k + 1]["role"] == "system":
            t = msgs[k + 1]["content"].split(",")[0].replace("time: ", "")
        who = "User" if m["role"] == "user" else "Companion"
        lines.append(f"({t}) {who}: " + m["content"].strip().replace("\n", " / "))
    user = ("CURRENT SUMMARY:\n" + (prev_summary or "(empty)") + "\n\nNEW MESSAGES:\n" + "\n".join(lines) + "\n")
    return {"messages": [{"role": "system", "content": SUMMARY_SYSTEM}, {"role": "user", "content": user},
                         {"role": "assistant", "content": target}]}


def build_synth(banned, per_chat, window, sum_per_chat=0):
    """Windowed examples from long synthetic chats (see the module docstring)."""
    # Claude's review layer (never edits Codex's files): reply patches applied
    # only when the old text still matches, and chats rejected outright.
    cdir = ROOT / "synth" / "claude"
    patches, rejected = {}, set()
    if (cdir / "patches.jsonl").exists():
        for line in (cdir / "patches.jsonl").read_text().splitlines():
            if line.strip():
                p = json.loads(line)
                patches.setdefault(p["id"], []).append(p)
    if (cdir / "rejected.txt").exists():
        rejected = {l.split()[0] for l in (cdir / "rejected.txt").read_text().splitlines()
                    if l.strip() and not l.startswith("#")}
    sums = load_summaries(cdir / "summaries")
    out, n, applied, stale, with_sum, sum_ex, n_warm = [], 0, 0, 0, 0, 0, 0
    for src in sorted((ROOT / "synth").glob("long-*.jsonl")):
        for i, line in enumerate(src.read_text().splitlines(), 1):
            if not line.strip():
                continue
            conv = json.loads(line)
            if conv["meta"]["id"] in rejected:
                continue
            for p in patches.get(conv["meta"]["id"], []):
                m = conv["messages"][p["index"]] if p["index"] < len(conv["messages"]) else None
                if m and m["role"] == "assistant" and m["content"] == p["old"]:
                    m["content"] = p["new"]
                    applied += 1
                else:
                    stale += 1
            check(conv, f"synth/{src.name}:{i} ({conv['meta']['id']})", banned)
            n += 1
            msgs = conv["messages"]
            replies = [j for j, m in enumerate(msgs) if m["role"] == "assistant"]
            rng = random.Random(conv["meta"]["id"])
            cps = sums.get(conv["meta"]["id"], {})
            pos = [k for k, m in enumerate(msgs) if k and m["role"] != "system"]  # message n -> msgs[pos[n-1]]
            # always train on her replies to affection (kiss/hug/love/miss), then fill randomly
            warm = [j for j in replies if AFFECTION.search(msgs[pos[pos.index(j) - 1]]["content"])]
            rest = [j for j in replies if j not in warm]
            picked = warm + rng.sample(rest, max(0, min(per_chat - len(warm), len(rest))))
            n_warm += len(warm)
            for j in sorted(picked):
                r = pos.index(j) + 1
                c = max((cp for cp in cps if cp <= r - MIN_RECENT), default=0)
                if c:
                    hist = [msgs[pos[i]] for i in range(c, r - 1)]
                else:
                    hist = [m for m in msgs[1:j] if m["role"] != "system"][-window:]
                while hist and hist[0]["role"] != "user":
                    hist = hist[1:]
                ctx = [dict(msgs[j - 1])] if msgs[j - 1]["role"] == "system" else []
                if c:
                    line = "earlier: " + cps[c]
                    ctx = [{"role": "system", "content": (ctx[0]["content"] + "\n" + line) if ctx else line}]
                    with_sum += 1
                out.append({"messages": [msgs[0]] + hist + ctx + [msgs[j]]})
            if cps and sum_per_chat:
                order = sorted(cps)
                for cp in sorted(rng.sample(order, min(sum_per_chat, len(order)))):
                    prev = max((x for x in order if x < cp), default=0)
                    out.append(summary_example(msgs, pos, prev, cp, cps.get(prev, ""), cps[cp]))
                    sum_ex += 1
    print(f"synth: {n} long chats ({len(rejected)} rejected, {applied} patches applied, {stale} stale) -> "
          f"{len(out)} examples ({per_chat} per chat, window {window}; {with_sum} with a summary, "
          f"{sum_ex} summary-writing, {n_warm} affection replies always kept)")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--synth", action="store_true", help="add windowed examples from data/synth/long-*.jsonl to train")
    ap.add_argument("--per-chat", type=int, default=6)
    ap.add_argument("--window", type=int, default=16)
    ap.add_argument("--sum-per-chat", type=int, default=2, help="summary-writing examples per long chat (run 13)")
    args = ap.parse_args()
    banned = eval_messages()
    synth = ({"per_chat": args.per_chat, "window": args.window, "sum_per_chat": args.sum_per_chat}
             if args.synth else None)
    try:
        for name in ("train", "valid"):
            build(name, banned, synth)
    except AssertionError as e:
        sys.exit(f"invalid data: {e}")
