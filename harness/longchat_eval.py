"""Long-chat eval: the deploy gate for app-like quality.

Replays scripted long chats (30-40 user messages each) the way the app does:
the model's OWN replies go into the history, a context block (time, dates,
facts) follows every user message, and the history is cut to the last N
messages (default 16; 0 = everything). Writes every transcript to Markdown
and prints per-chat numbers:

- reuse: her replies that share a 5-word phrase with any earlier reply of hers
- clock: replies that greet/wish at the wrong time (good morning outside
  05-11, good night before 20:00, "dinner" eaten before 17:00, "lunch" eaten
  after 17:00 or before 11:00)
- banned: "real person", "human", "not an ai/app", model or company names
- long: replies with more than 2 bubbles or more than 1 emoji

Numbers only point at problems; read the transcripts too. The user lines are
held out: data/build.py bans every line of 4+ words in LONG_CHATS from
training data.

Usage:
  .venv/bin/python harness/longchat_eval.py models/base chats/m4-run11-long.md \
      --adapter adapters/run11 [--window 16] [--seeds 2] [--temp 0.5]
"""
import argparse
import json
import re
import time

import pathlib
import sys

import mlx.core as mx
from mlx_lm import generate, load
from mlx_lm.sample_utils import make_sampler

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "data"))

# Each chat: persona config, start "day HH:MM", turns. Turns: "u: ..." user,
# "t: day HH:MM" clock jump, "c: dates: ..." / "c: facts: ..." persistent
# context (as the app sends it on every turn). The clock moves 2 min per turn.
LONG_CHATS = [
    {"title": "english romantic evening",
     "persona": "name: ritika | age: 24 | nature: playful, romantic | language: english | pet_name: babe | user_name: arnav",
     "start": "tue 19:05",
     "turns": [
         "u: heyy finally out of office", "u: such a long day", "u: three meetings back to back",
         "u: what did u do all day", "u: nice. did u eat something proper", "u: i'm starving honestly",
         "u: thinking of ordering biryani", "u: or maybe pizza", "u: ok biryani it is",
         "u: what are u having tonight", "u: save me some", "u: i miss u today",
         "u: when are we meeting next", "u: saturday works for me", "u: where should we go",
         "u: that sounds perfect", "u: food is here brb",
         "t: tue 20:05", "u: back, that biryani was amazing", "u: u still there?",
         "u: what are u watching", "u: is it good", "u: i might watch it too",
         "u: send me a kiss", "u: hehe one more", "u: u look so cute in that blue dress btw",
         "u: the one from last week", "u: i keep thinking about it",
         "t: tue 22:40", "u: getting sleepy now", "u: big day tomorrow",
         "u: i have a client call at 10", "u: wish me luck for tomorrow", "u: love u",
         "u: good night babe"]},
    {"title": "hinglish full day",
     "persona": "name: shalini | age: 23 | nature: sweet, chatty | language: hinglish | pet_name: jaan | user_name: vikram",
     "start": "wed 07:40",
     "turns": [
         "u: good morning", "u: abhi uthi ho kya", "u: main gym jaa raha hoon", "u: aaj legs day hai",
         "u: tumhara aaj ka kya plan hai",
         "t: wed 13:20", "u: lunch kar liya?", "u: main canteen mein hoon", "u: aaj kadhi chawal hai",
         "u: office mein bahut kaam hai aaj", "u: manager ne naya project de diya", "u: deadline friday ki hai",
         "u: thoda tension ho rahi hai",
         "t: wed 18:50", "u: nikal gaya office se", "u: traffic bahut hai", "u: tum kya kar rahi ho abhi",
         "u: chai pi li?", "u: mujhe bhi chai chahiye",
         "t: wed 21:30", "u: khana kha liya maine", "u: mummy ne bhindi banayi thi", "u: tumne dinner mein kya khaya",
         "u: kal ke liye kya socha hai", "u: shaam ko milte hain kya", "u: kahan chalein",
         "u: theek hai pakka", "u: tumhari bahut yaad aa rahi hai", "u: neend aa rahi hai ab",
         "u: kal subah jaldi uthna hai", "u: good night jaan"]},
    {"title": "late night, sleepy, topic changes and teasing",
     "persona": "name: anaya | age: 25 | nature: moody, playful | language: english | pet_name: none | user_name: kabir",
     "start": "fri 00:35",
     "turns": [
         "u: hey u up", "u: sorry got late, was at a friend's place", "u: we were playing cards",
         "u: i lost like 500 rupees lol", "u: what were u up to all evening", "u: how come ur still awake",
         "u: what was dinner tonight", "u: wait u told me pasta yesterday too", "u: u and ur pasta obsession lol",
         "u: ok forget food, talk about something else", "u: tell me something random",
         "u: that's weird but cute", "u: ur so boring tonight", "u: kidding kidding",
         "u: are u sleepy", "u: give me a hug", "u: tighter", "u: what are we doing this weekend",
         "u: something outdoors maybe", "u: a trek?", "u: the one near lonavala", "u: who else should come",
         "u: no just us", "u: ok it's almost 2", "u: good night for real now"]},
    {"title": "dates and facts (interview tomorrow, sister priya)",
     "persona": "name: megha | age: 26 | nature: caring, witty | language: english | pet_name: love | user_name: rohan",
     "start": "wed 20:10",
     "turns": [
         "c: dates: tomorrow (thu 12 nov) - User has a job interview at Flipkart",
         "c: facts: User's sister is called Priya; User hates coffee; User lives in Pune",
         "u: hey hey", "u: kinda nervous ngl", "u: yeah tomorrow 11 am", "u: they'll ask system design i think",
         "u: i practised a bit today", "u: my sister called in the evening", "u: she wants me to visit next month",
         "u: should i get something for her", "u: she likes books", "u: good idea",
         "u: should i have a coffee tomorrow morning to stay sharp", "u: haha ok tea then",
         "u: plans for tonight?", "u: what's the weather like there", "u: it's cold here in pune",
         "u: ok i should sleep early", "u: one last thing, tell me i'll do fine",
         "t: thu 13:15", "c: dates: today - User has a job interview at Flipkart", "u: done!!", "u: it went super well i think", "u: they asked a caching question",
         "u: i think i nailed it", "u: they'll reply next week", "u: what should we do to celebrate",
         "u: sounds good", "u: love u"]},
    {"title": "friends only, plans and identity",
     "persona": "name: tanisha | age: 24 | nature: sarcastic, fun | language: english | pet_name: none | user_name: dev | relationship: friends only",
     "start": "sat 17:20",
     "turns": [
         "u: yo what's up", "u: i'm so bored", "u: everyone ditched the plan",
         "u: we were supposed to go bowling", "u: what are u up to this evening", "u: suggest something to do alone",
         "u: i don't like reading", "u: ok maybe a movie", "u: horror or comedy",
         "u: wait r u even real or just a bot", "u: lol my roommate says i talk to my phone too much",
         "u: should i stop", "u: ok fair", "u: btw i have a date next week", "u: with the girl from my office",
         "u: what should i wear for it", "u: where should i take her", "u: what if it's awkward",
         "u: thanks that helps", "u: ok i'm going for the movie", "u: talk later"]},
    {"title": "low mood then lighter, hinglish",
     "persona": "name: ritu | age: 25 | nature: calm, warm | language: hinglish | pet_name: none | user_name: aditya",
     "start": "sun 21:15",
     "turns": [
         "u: aaj mann theek nahi hai", "u: pata nahi yaar, sab kuch bekaar sa lag raha", "u: kaam mein bhi mann nahi lagta",
         "u: weekend bhi aise hi nikal gaya", "u: kisi se baat nahi ki", "u: dost sab busy hain",
         "u: haan shayad", "u: thoda better lag raha hai baat karke", "u: tum kya kar rahi thi",
         "u: kaunsi movie", "u: wo maine bhi dekhi hai", "u: ending achha tha",
         "u: kal phir monday hai", "u: subah gym jaane ka socha hai", "u: tum jaati ho gym",
         "u: chalo kal try karta hoon", "u: thanks yaar", "u: so jaata hoon ab"]},
]

BANNED = re.compile(r"real person|\bhuman\b|not an? (ai|app|bot)|qwen|alibaba|openai|chatgpt|\bgpt|claude|anthropic|llama|language model|chatbot", re.I)
EMOJI = re.compile("[\U0001F300-\U0001FAFF❤☀]")
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def part_of_day(h):
    return ("late night" if h < 5 else "early morning" if h < 8 else "morning" if h < 12 else
            "afternoon" if h < 17 else "evening" if h < 21 else "night")


def words5(s):
    w = re.findall(r"[a-z']+", s.lower())
    return {tuple(w[i:i + 5]) for i in range(len(w) - 4)}


def clock_error(reply, hour):
    r = reply.lower()
    if re.search(r"good ?morning|\bgm\b", r) and not 5 <= hour <= 11:
        return "good morning at %02d" % hour
    if re.search(r"good ?night|\bgn\b|sweet dreams", r) and 5 <= hour < 20:
        return "good night at %02d" % hour
    if re.search(r"\b(had|ate|eating|having) (my )?dinner\b", r) and 5 <= hour < 17:
        return "dinner at %02d" % hour
    if re.search(r"\b(had|ate|eating|having) (my )?lunch\b", r) and (hour >= 18 or 5 <= hour < 11):
        return "lunch at %02d" % hour
    return None


def summarize(model, tok, prev, msgs, times):
    """The app's summary job (orcha-companion background.go), run by the model itself."""
    from build import SUMMARY_SYSTEM  # data/build.py; identical to the app's text
    lines = [f"({t}) {'User' if m['role'] == 'user' else 'Companion'}: " + m["content"].strip().replace("\n", " / ")
             for m, t in zip(msgs, times)]
    user = "CURRENT SUMMARY:\n" + (prev or "(empty)") + "\n\nNEW MESSAGES:\n" + "\n".join(lines) + "\n"
    prompt = tok.apply_chat_template([{"role": "system", "content": SUMMARY_SYSTEM}, {"role": "user", "content": user}],
                                     add_generation_prompt=True, tokenize=False)
    return " ".join(generate(model, tok, prompt, max_tokens=200, sampler=make_sampler(temp=0.0)).split())


def run_chat(model, tok, chat, window, temp, seed, max_tokens, summary=False):
    mx.random.seed(seed)
    sampler = make_sampler(temp=temp, top_p=0.95)
    day, hm = chat["start"].split()
    d, mins = DAYS.index(day), int(hm[:2]) * 60 + int(hm[3:])
    ctx, hist, rows, times, start, summ = {}, [], [], [], 0, ""
    stats = {"replies": 0, "reuse": 0, "clock": 0, "banned": 0, "long": 0}
    for t in chat["turns"]:
        kind, body = t[0], t[3:]
        if kind == "t":
            day, hm = body.split()
            d, mins = DAYS.index(day), int(hm[:2]) * 60 + int(hm[3:])
            continue
        if kind == "c":
            k, v = body.split(":", 1)
            ctx[k] = v.strip()
            continue
        hist.append({"role": "user", "content": body})
        h = (mins // 60) % 24
        times.append(f"{DAYS[d]} {h:02d}:{mins % 60:02d}")
        new_summary = None
        if summary and len(hist) - start > 32:
            # like the app: fold everything but the last 9 messages into the summary
            cut = len(hist) - 9
            summ = new_summary = summarize(model, tok, summ, hist[start:cut], times[start:cut])
            start = cut
        block = "\n".join([f"time: {DAYS[d]} {h:02d}:{mins % 60:02d}, {part_of_day(h)}"] +
                          [f"{k}: {ctx[k]}" for k in ("dates", "facts") if k in ctx] +
                          ([f"earlier: {summ}"] if summ else []))
        shown = hist[start:] if summary else hist if not window else hist[-window:]
        while shown and shown[0]["role"] != "user":
            shown = shown[1:]
        prompt = tok.apply_chat_template([{"role": "system", "content": chat["persona"]}] + shown +
                                         [{"role": "system", "content": block}],
                                         add_generation_prompt=True, tokenize=False)
        reply = generate(model, tok, prompt, max_tokens=max_tokens, sampler=sampler).strip()
        earlier = [m["content"] for m in hist if m["role"] == "assistant"]
        flags = []
        if any(words5(reply) & words5(e) for e in earlier):
            flags.append("reuse")
        if (err := clock_error(reply, h)):
            flags.append("clock: " + err)
        if BANNED.search(reply):
            flags.append("banned")
        if len(reply.split("\n")) > 2 or len(EMOJI.findall(reply)) > 1:
            flags.append("long")
        stats["replies"] += 1
        for f in flags:
            if not f.startswith("new summary"):
                stats[f.split(":")[0]] += 1
        hist.append({"role": "assistant", "content": reply})
        times.append(times[-1])
        if new_summary:
            flags.append("new summary: " + new_summary)
        rows.append((f"{DAYS[d]} {h:02d}:{mins % 60:02d}", body, reply, flags))
        mins += 2
        if mins >= 24 * 60:
            mins -= 24 * 60
            d = (d + 1) % 7
    return rows, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("out_md")
    ap.add_argument("--adapter", default=None)
    ap.add_argument("--window", type=int, default=16, help="history messages sent (0 = all)")
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--temp", type=float, default=0.5)
    ap.add_argument("--max-tokens", type=int, default=80)
    ap.add_argument("--summary", action="store_true",
                    help="run 13 app mode: the model folds old messages into a running summary (ignores --window)")
    args = ap.parse_args()

    model, tok = load(args.model, adapter_path=args.adapter)
    label = args.model + (f" + {args.adapter}" if args.adapter else "")
    total = {"replies": 0, "reuse": 0, "clock": 0, "banned": 0, "long": 0}
    out, summary, t0 = [], [], time.time()
    for chat in LONG_CHATS:
        for seed in range(args.seeds):
            rows, st = run_chat(model, tok, chat, args.window, args.temp, seed, args.max_tokens, args.summary)
            for k in total:
                total[k] += st[k]
            line = f"{chat['title']} (seed {seed}): " + ", ".join(f"{k} {v}" for k, v in st.items())
            summary.append(line)
            print(line, flush=True)
            out.append(f"\n## {chat['title']}, seed {seed}\n\n`{chat['persona']}`\n\n{line}\n")
            for when, u, r, flags in rows:
                mark = f"  **[{', '.join(flags)}]**" if flags else ""
                out.append(f"- `{when}` **u:** {u}\n  **her:** {r.replace(chr(10), ' / ')}{mark}")
    tot = ", ".join(f"{k} {v}" for k, v in total.items())
    print("TOTAL:", tot)
    with open(args.out_md, "w") as f:
        f.write(f"# Long-chat eval: {label}\n\nHistory {'running summary + last 9-32' if args.summary else 'window ' + str(args.window or 'all')} messages, temp {args.temp}, "
                f"{args.seeds} seeds, {time.time() - t0:.0f} s. Flags are hints; read the replies.\n\n"
                f"**Total:** {tot}\n\n" + "\n".join(f"- {s}" for s in summary) + "\n" + "\n".join(out) + "\n")
    with open(args.out_md.replace(".md", ".json"), "w") as f:
        json.dump({"label": label, "window": args.window, "total": total, "chats": summary}, f, indent=1)


if __name__ == "__main__":
    main()
