"""Cut each long Claude chat into summary tasks (run 13).

Writes data/synth/claude/sumtasks/<id>.txt: the chat as numbered messages with
times, plus the checkpoints a summary is needed at (every EVERY messages, the
last one at least 8 messages before the end). Writers answer in
data/synth/claude/summaries/<id>.json:
  {"id": "...", "checkpoints": [{"through": 24, "summary": "..."}, ...]}
"""
import json
import pathlib

EVERY = 24
D = pathlib.Path(__file__).parent


def convo(msgs):
    """Numbered user/assistant messages with the time of each (from the context line)."""
    out, t = [], ""
    for k, m in enumerate(msgs[1:], 1):
        if m["role"] == "system":
            t = m["content"].split(",")[0].replace("time: ", "")
            if out and out[-1]["role"] == "user":
                out[-1]["time"] = t
            continue
        out.append({"role": m["role"], "text": m["content"], "time": t, "idx": k})
    for i, m in enumerate(out):
        if m["role"] == "assistant" and i and not m["time"]:
            m["time"] = out[i - 1]["time"]
    return out


def checkpoints(n):
    return list(range(EVERY, n - 7, EVERY))


if __name__ == "__main__":
    tot = 0
    for line in (D.parent / "long-claude.jsonl").read_text().splitlines():
        c = json.loads(line)
        cv = convo(c["messages"])
        assert all(cv[i]["role"] == ("user" if i % 2 == 0 else "assistant") for i in range(len(cv))), c["meta"]["id"]
        cps = checkpoints(len(cv))
        tot += len(cps)
        p = c["messages"][0]["content"]
        lines = [f"chat {c['meta']['id']} | persona: {p}", f"summaries needed through messages: {cps}", ""]
        for i, m in enumerate(cv, 1):
            who = "User" if m["role"] == "user" else "Companion"
            lines.append(f"[{i}] ({m['time']}) {who}: " + m["text"].replace("\n", " / "))
            if i in cps:
                lines.append(f"---- checkpoint {i} ----")
        (D / "sumtasks" / f"{c['meta']['id']}.txt").write_text("\n".join(lines) + "\n")
    print(tot, "summaries needed")
