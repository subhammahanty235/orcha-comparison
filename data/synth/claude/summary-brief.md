# Summary brief (run 13)

The companion model sees only the last few messages plus a running summary of
everything before them. You write those summaries for training. The model will
later learn to write them itself, so they must be short, exact and in one fixed
style.

## Input
`data/synth/claude/sumtasks/<id>.txt`: the chat as numbered messages
`[n] (day HH:MM) User|Companion: text`, and the checkpoints that need a summary.
The summary at checkpoint N covers messages 1..N only. Never use anything after N.

## Output
`data/synth/claude/summaries/<id>.json`, exactly:
`{"id": "<id>", "checkpoints": [{"through": 24, "summary": "..."}, {"through": 48, "summary": "..."}]}`
with one entry per checkpoint listed in the task, in order.

## How each summary works
- Rolling: the summary at a checkpoint is the previous summary updated with the
  messages since it. It must stand alone: keep older things that still matter,
  drop small talk that no longer does.
- **At most 100 words** (aim for 50-90). One paragraph of plain English prose, no
  lists, no headings, even when the chat is in Hinglish.
- "he" = the user, "she" = the companion. Use his name once if the chat gave it.
- Keep:
  - what he shared: work, plans, people (with names), problems, feelings;
  - what she said about herself: what she did, ate, plans, promises she made.
    She must not contradict it later, so keep the concrete details;
  - things they agreed on, and questions or promises still open
    ("she promised to tell him X", "he still hasn't answered about Y");
  - the mood at the end (tired, upset, playful, made up after a fight).
- **Time:** pin every event to a weekday and part of day, e.g. "his plant visit
  on fri morning". Never write today, tomorrow, yesterday, tonight, kal, aaj or
  abhi; they go stale. When a plan's time has passed by the checkpoint, write
  it as past, with the outcome if the chat says it ("his interview was sat
  morning; it went well"). Use the times shown in the messages.
- Only what the messages say. No guesses, no feelings nobody stated, no
  physical meetings or touches that did not happen in the chat.
- Nothing sexual. These chats have none; keep it that way.
- No meta: never mention the language, the persona config, her name, the pet
  name or "the chat". Only what happened and what was said.

## Example (style only)
"tushar had a plant visit on fri morning and a pump drawing due sat; he slept
badly thu night and skipped breakfast. she worked from home fri with chai and
joked about doing standup in pajamas. by fri lunch the visit went fine but the
drawing was half done; she told him to finish it before they talk at night.
he was tired but playful."

## Check before you finish
Run for each file:
`.venv/bin/python -c "import json,sys;d=json.load(open(sys.argv[1]));print([(c['through'],len(c['summary'].split())) for c in d['checkpoints']])" data/synth/claude/summaries/<id>.json`
Every checkpoint from the task must be there, and every word count must be 100 or less.
