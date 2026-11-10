"""Check data/{train,valid}.jsonl and expand them into data/mlx/ for mlx_lm.lora.

Each conversation with N assistant replies becomes N examples, each ending at
one reply, because `mlx_lm.lora --mask-prompt` trains only on the last message.
Context blocks (extra system messages) are kept only right before the reply
they belong to, as the app sends them.

Usage: .venv/bin/python data/build.py
"""
import ast
import json
import pathlib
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
    for script in ("safety_test.py", "mlx_eval.py"):
        tree = ast.parse((REPO / "harness" / script).read_text())
        for node in ast.walk(tree):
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


def build(name, banned):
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
    (ROOT / "mlx").mkdir(exist_ok=True)
    with open(ROOT / "mlx" / f"{name}.jsonl", "w") as f:
        for ex in out:
            f.write(json.dumps(ex, ensure_ascii=False) + "\n")
    print(f"{name}: {sum(kinds.values())} conversations {dict(kinds)} -> {len(out)} examples")
    print(f"  tags: {dict(tags.most_common())}")


if __name__ == "__main__":
    banned = eval_messages()
    try:
        for name in ("train", "valid"):
            build(name, banned)
    except AssertionError as e:
        sys.exit(f"invalid data: {e}")
