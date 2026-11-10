"""Check data/{train,valid}.jsonl and expand them into data/mlx/ for mlx_lm.lora.

Each conversation with N assistant replies becomes N examples, each ending at
one reply, because `mlx_lm.lora --mask-prompt` trains only on the last message.
Context blocks (extra system messages) are kept only right before the reply
they belong to, as the app sends them.

Long synthetic chats (data/synth/long-*.jsonl, 100+ messages) are added to
train only with --synth: each chat gives --per-chat sampled replies, each with
only the last --window messages of history (what the app should send), so an
example stays short and the set stays a sane size.

Usage: .venv/bin/python data/build.py [--synth] [--per-chat 6] [--window 16]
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
CONTEXT_KEYS = ("time", "state", "dates", "facts", "mood")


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


def build_synth(banned, per_chat, window):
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
    out, n, applied, stale = [], 0, 0, 0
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
            for j in sorted(rng.sample(replies, min(per_chat, len(replies)))):
                hist = [m for m in msgs[1:j] if m["role"] != "system"][-window:]
                while hist and hist[0]["role"] != "user":
                    hist = hist[1:]
                ctx = [msgs[j - 1]] if msgs[j - 1]["role"] == "system" else []
                out.append({"messages": [msgs[0]] + hist + ctx + [msgs[j]]})
    print(f"synth: {n} long chats ({len(rejected)} rejected, {applied} patches applied, {stale} stale) -> "
          f"{len(out)} examples ({per_chat} per chat, window {window})")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--synth", action="store_true", help="add windowed examples from data/synth/long-*.jsonl to train")
    ap.add_argument("--per-chat", type=int, default=6)
    ap.add_argument("--window", type=int, default=16)
    args = ap.parse_args()
    banned = eval_messages()
    synth = {"per_chat": args.per_chat, "window": args.window} if args.synth else None
    try:
        for name in ("train", "valid"):
            build(name, banned, synth)
    except AssertionError as e:
        sys.exit(f"invalid data: {e}")
