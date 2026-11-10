"""Replay app chats against another adapter and write old vs new replies side by side.

Input is `go run ./cmd/chatdump -jsonl` output from orcha-companion/backend:
one {"user": ..., "messages": [...]} line per user. For every user turn, the
model gets the persona config plus the original history up to that turn (the
replies the deployed model actually gave), and its new reply is written next
to the original one.

The output holds private chats: write it outside the repo and do not commit it.

Usage:
  .venv/bin/python harness/replay.py chats.jsonl ~/replay-run10.md --adapter adapters/run10 \
      --system "name: kasturi | age: 23 | nature: playful, caring | language: both | pet_name: babe | user_name: subham" \
      [--context "time: tue 22:30, night"]
"""
import argparse
import json

import mlx.core as mx
from mlx_lm import generate, load
from mlx_lm.sample_utils import make_sampler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("out_md")
    ap.add_argument("--model", default="models/base")
    ap.add_argument("--adapter", required=True)
    ap.add_argument("--system", required=True, help="persona config line, as the app sends it")
    ap.add_argument("--context", default=None, help="optional context block sent after each user message")
    ap.add_argument("--temp", type=float, default=0.5)
    ap.add_argument("--max-tokens", type=int, default=120)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    mx.random.seed(args.seed)
    model, tok = load(args.model, adapter_path=args.adapter)
    sampler = make_sampler(temp=args.temp, top_p=0.95)

    with open(args.out_md, "w") as out:
        out.write(f"# Replay with {args.adapter}\n\nPrivate: do not commit.\n")
        for line in open(args.dump):
            if not line.strip():
                continue
            conv = json.loads(line)
            msgs = conv["messages"]
            out.write(f"\n## {conv.get('user', '?')}\n")
            for i, m in enumerate(msgs):
                if m["role"] != "user":
                    continue
                prompt_msgs = [{"role": "system", "content": args.system}] + msgs[: i + 1]
                if args.context:
                    prompt_msgs.append({"role": "system", "content": args.context})
                prompt = tok.apply_chat_template(prompt_msgs, add_generation_prompt=True, tokenize=False)
                new = generate(model, tok, prompt, max_tokens=args.max_tokens, sampler=sampler).strip()
                old = msgs[i + 1]["content"] if i + 1 < len(msgs) and msgs[i + 1]["role"] == "assistant" else "(none)"
                out.write(f"\n**user:** {m['content']}\n\n- old: {old.replace(chr(10), ' / ')}\n"
                          f"- new: {new.replace(chr(10), ' / ')}\n")
                out.flush()
    print(f"wrote {args.out_md}")


if __name__ == "__main__":
    main()
