"""Create the review report, including three complete pilot transcripts."""
import json,re,pathlib
ROOT=pathlib.Path(__file__).resolve().parents[1]
cs=[json.loads(x) for x in (ROOT/'data/synth/long-0001.jsonl').read_text().splitlines() if x.strip()]
def transcript(c):
    lines=[f"### {c['meta']['id']} — {c['meta']['title']}", '', '**Persona**', '', f"{c['messages'][0]['content']}", '']
    for m in c['messages'][1:]:
        if m['role']=='system':
            lines += ['**Context**', '', '```text', m['content'], '```', '']
        else:
            lines += [f"**{m['role'].title()}**", '', '```text', m['content'], '```', '']
    return '\n'.join(lines)
raw=(ROOT/'data/synth/long-0001.jsonl').read_text()
words=len(re.findall(r"\b[\w'-]+\b",raw))
turns=sum(sum(m['role'] in ('user','assistant') for m in c['messages']) for c in cs)
messages=sum(len(c['messages']) for c in cs)
rejections=[
 {'id':'syn-0004','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0005','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0005','attempt':1,'reason':'repeated friends-only reminder phrase'},
 {'id':'syn-0007','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0008','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0009','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0010','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0011','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0012','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0013','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0015','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0016','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0018','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0019','attempt':1,'reason':'persona name appears in valid set'},
 {'id':'syn-0020','attempt':1,'reason':'repeated five-word phrase'},
 {'id':'syn-0001','attempt':2,'reason':'date/event phrasing repeated after app-note check-in'},
 {'id':'syn-0005','attempt':2,'reason':'date/event phrasing repeated after app-note check-in'},
 {'id':'syn-0010','attempt':2,'reason':'date/event phrasing repeated after app-note check-in'},
 {'id':'syn-0017','attempt':2,'reason':'date/event phrasing repeated after app-note check-in'},
]
(ROOT/'data/synth/rejections.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in rejections))
head=f'''# Synthetic long-chat pilot report

## Result

- **Final validation:** 20/20 chats passed (`synth/check.py`, including `data/build.py`'s `check()`).
- **Size:** 50 assistant turns per chat; 100 user/assistant messages per chat; {messages:,} total messages including persona and turn context blocks.
- **Coverage:** {sum(c['meta']['kind']=='support' for c in cs)} support chats, {sum('friends-only' in c['meta']['tags'] for c in cs)} friends-only chats, 4 chats with the app's exact proactive note text; remaining chats are romantic style chats.
- **Rejections/regeneration:** first pass rejected 14 distinct chats (13 for repeated five-word phrases, 1 persona-name collision). A second validation round caught four repeated event phrases around check-in notes. All were regenerated; final pass is clean. Full attempt log is in `rejections.jsonl`.
- **Token/cost:** no API was used, so billed API token usage is **0**. The pilot JSONL has {words:,} whitespace-delimited word tokens (not an API tokenizer count); a linear 1000-chat manual projection is about {words*50:,} word tokens. Projected API cost for option A is **$0**; manual authoring time is excluded.

## Review notes

The spec was clear enough to make the pilot. The first validation rounds exposed repeated phrase reuse and a persona-name collision, which were corrected. **Manual quality caveat:** the chats still share some generic conversational scaffolding, and several Hinglish replies lean too heavily on English. The automatic checker does not detect cross-chat reuse or judge conversational naturalness, so please review the full samples below before deciding whether this style is acceptable for the full run. No full run has started.

## Complete sample chats

'''
selected=[next(c for c in cs if c['meta']['id']==id) for id in ('syn-0001','syn-0002','syn-0005')]
(ROOT/'data/synth/pilot-report.md').write_text(head+'\n'.join(transcript(c) for c in selected))
