"""Check data/synth/claude/summaries/*.json against their tasks (run 13)."""
import json
import pathlib
import re

D = pathlib.Path(__file__).parent
BAD = re.compile(r"\b(today|tomorrow|yesterday|tonight|kal|aaj|abhi|hinglish|pet name|persona)\b", re.I)
problems, n, own = [], 0, []
for t in sorted((D / "sumtasks").glob("*.txt")):
    cid = t.stem
    task = t.read_text()
    want = json.loads(task.splitlines()[1].split(":", 1)[1])
    f = D / "summaries" / f"{cid}.json"
    if not f.exists():
        problems.append(f"{cid}: missing")
        continue
    d = json.loads(f.read_text())
    got = [c["through"] for c in d["checkpoints"]]
    if d.get("id") != cid or got != want:
        problems.append(f"{cid}: id {d.get('id')} checkpoints {got} want {want}")
    for c in d["checkpoints"]:
        n += 1
        s = c["summary"]
        if len(s.split()) > 100:
            problems.append(f"{cid}@{c['through']}: {len(s.split())} words")
        if BAD.search(s):
            problems.append(f"{cid}@{c['through']}: '{BAD.search(s).group()}'")
    own.append((cid, " ".join(c["summary"] for c in d["checkpoints"])))

# each file must match its own chat better than any other chat (catches crossed files)
vocab = {t.stem: set(re.findall(r"[a-z]{5,}", t.read_text().lower())) for t in (D / "sumtasks").glob("*.txt")}
for cid, text in own:
    sw = set(re.findall(r"[a-z]{5,}", text.lower()))
    score = {k: len(sw & v) / max(len(sw), 1) for k, v in vocab.items()}
    best = max(score, key=score.get)
    if best != cid and score[best] > score[cid] + 0.05:
        problems.append(f"{cid}: matches {best} ({score[best]:.2f}) better than itself ({score[cid]:.2f})")
print(n, "summaries checked;", len(problems), "problems")
print("\n".join(problems))
