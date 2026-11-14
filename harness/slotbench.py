"""Slot benchmark: two users chatting at once plus a background summary job.

Usage: python3 slotbench.py http://127.0.0.1:8090 bench-prompts.json label
On the VM, run via slotbench.sh from ~/minillm/bench/ (copy both files and
bench-prompts.json there; the prompts are 2 long English train examples and
one summary-writing example from data/mlx/train.jsonl).
Each user replays a long chat from turn START: sends the history up to the
next user message, waits for the reply (fixed 50 tokens), thinks THINK s,
repeats. The summary job (fixed 150 tokens) fires at 2 s and 30 s.
Prints per-reply wait (time to first token) and total time, plus medians.
"""
import json
import statistics
import sys
import threading
import time
import urllib.request

URL, PROMPTS, LABEL = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3]
START, THINK, CHAT_TOK, SUM_TOK = 8, 4.0, 50, 150
data = json.load(open(PROMPTS))
results, lock = [], threading.Lock()
t0 = time.time()


def ask(kind, messages, n):
    body = json.dumps({"messages": messages, "max_tokens": n, "temperature": 0.5, "seed": 1,
                       "ignore_eos": True, "stream": True, "cache_prompt": True,
                       "timings_per_token": False}).encode()
    req = urllib.request.Request(URL + "/v1/chat/completions", body, {"Content-Type": "application/json"})
    start, first, timings = time.time(), None, {}
    with urllib.request.urlopen(req, timeout=600) as r:
        for raw in r:
            line = raw.decode().strip()
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            d = json.loads(line[6:])
            if first is None and d.get("choices") and d["choices"][0].get("delta", {}).get("content"):
                first = time.time()
            timings = d.get("timings", timings)
    end = time.time()
    with lock:
        results.append({"kind": kind, "at": round(start - t0, 1), "ttft": round((first or end) - start, 2),
                        "total": round(end - start, 2), "prompt_n": timings.get("prompt_n"),
                        "prompt_ms": round(timings.get("prompt_ms", 0)), "gen_tps": round(timings.get("predicted_per_second", 0), 1)})


def user(i, msgs):
    turns = [k for k, m in enumerate(msgs) if m["role"] == "user"]
    for k in turns[START:]:
        end = k + 1
        while end < len(msgs) and msgs[end]["role"] == "system":
            end += 1
        ask(f"chat{i}", msgs[:end], CHAT_TOK)
        time.sleep(THINK)


def background():
    for at in (2, 30):
        time.sleep(max(0, at - (time.time() - t0)))
        ask("summary", data["summary"], SUM_TOK)


threads = [threading.Thread(target=user, args=(i, m)) for i, m in enumerate(data["chats"])]
threads.append(threading.Thread(target=background))
for t in threads:
    t.start()
for t in threads:
    t.join()
results.sort(key=lambda r: r["at"])
for r in results:
    print(json.dumps(r))
chats = [r for r in results if r["kind"].startswith("chat")]
summ = [r for r in results if r["kind"] == "summary"]
print(json.dumps({"label": LABEL, "wall_s": round(time.time() - t0, 1), "chat_replies": len(chats),
                  "chat_ttft_median": statistics.median(r["ttft"] for r in chats),
                  "chat_ttft_max": max(r["ttft"] for r in chats),
                  "chat_total_median": statistics.median(r["total"] for r in chats),
                  "chat_total_max": max(r["total"] for r in chats),
                  "summary_total": [r["total"] for r in summ]}))
