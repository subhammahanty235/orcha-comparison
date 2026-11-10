"""Strict structural and style checks for the long-chat synthetic pilot."""
import datetime, difflib, json, pathlib, re, sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'data'))
import build
DAYS=['mon','tue','wed','thu','fri','sat','sun']
EMOJI=re.compile('[\U0001F300-\U0001FAFF\U00002600-\U000027BF]')
BANNED=['as an ai language model',"i'm a real person","i'm human",'not an ai','not an app','openai','gpt','chatgpt','qwen','alibaba','claude','anthropic','llama','meta','google','gemini','language model','chatbot']
PET_WORDS={'jaan','jaanu','baby','babyy','babe','love','dear','sunshine','sweetheart','yaar'}
def check_file(path):
    banned=build.eval_messages(); valid_names=set()
    cardfile=ROOT/'data/synth/cards.jsonl'
    cards={}
    if cardfile.exists():
        cards={x['id']:x for x in (json.loads(z) for z in cardfile.read_text().splitlines() if z.strip())}
    for ln in (ROOT/'data/valid.jsonl').read_text().splitlines():
        if ln.strip():
            m=json.loads(ln)['messages'][0]['content']; z=re.search(r'name:\s*([a-z]+)',m)
            if z: valid_names.add(z.group(1))
    seen=set(); failures=[]; total=0
    for li,line in enumerate(path.read_text().splitlines(),1):
      if not line.strip(): continue
      total+=1; conv=json.loads(line); mid=conv.get('meta',{}).get('id','?'); m=conv['messages']; where=f'{path.name}:{li} ({mid})'
      try:
        build.check(conv,where,banned)
        assert mid not in seen, 'duplicate id'; seen.add(mid)
        assert re.fullmatch(r'syn-\d{4}',mid), 'bad id'
        persona=m[0]['content']; nm=re.search(r'name:\s*([a-z]+)',persona).group(1)
        assert nm not in valid_names, 'persona name occurs in valid set'
        friend='relationship: friends only' in persona
        turns=[x for x in m[1:] if x['role']!='system']
        assert 100 <= len(turns) <= 140, f'{len(turns)} conversational messages'
        assert len(turns)%2==0 and turns[-1]['role']=='assistant'
        prev='user'; replies=[]; contexts=[]; last_clock=None
        i=1
        while i<len(m):
          x=m[i]
          if x['role']=='user':
            assert i+2<len(m) and m[i+1]['role']=='system' and m[i+2]['role']=='assistant','missing per-reply context'
            ctx=m[i+1]['content']; contexts.append(ctx)
            tm=re.search(r'time: (mon|tue|wed|thu|fri|sat|sun) (\d\d):(\d\d), (.+)',ctx)
            assert tm,'time line missing or malformed'
            day,hh,mm,p=tm.group(1),int(tm.group(2)),int(tm.group(3)),tm.group(4)
            expected='late night' if hh<5 else 'early morning' if hh<8 else 'morning' if hh<12 else 'afternoon' if hh<17 else 'evening' if hh<21 else 'night'
            assert p==expected,'part of day mismatch'
            stamp=(DAYS.index(day),hh*60+mm)
            if last_clock:
              d0,t0=last_clock; d1,t1=stamp
              assert (d1>d0 and t1<t0) or (d1==d0 and t1>=t0), 'clock moved backwards or weekday inconsistent'
            last_clock=stamp
            card=cards.get(mid)
            if card:
              actual=datetime.date.fromisoformat(card['date'])
              for when,wd,dd,month in re.findall(r'\b(today|tomorrow|yesterday|\d+ days ago|in \d+ days) \((mon|tue|wed|thu|fri|sat|sun) (\d{1,2}) (nov|dec)\)',ctx):
                target=actual
                if when=='tomorrow': target+=datetime.timedelta(days=1)
                elif when=='yesterday': target-=datetime.timedelta(days=1)
                elif when.endswith('days ago'): target-=datetime.timedelta(days=int(when.split()[0]))
                elif when.startswith('in '): target+=datetime.timedelta(days=int(when.split()[1]))
                assert target.weekday()==DAYS.index(wd) and target.day==int(dd) and target.strftime('%b').lower()==month, 'date weekday/calendar mismatch'
            a=m[i+2]; replies.append(a['content']); i+=3
          else: i+=1
        max_lines=3 if conv['meta']['kind']=='support' else 2
        for r in replies:
          assert len(r.splitlines())<=max_lines,'too many bubbles'
          assert len(EMOJI.findall(r))<=1,'multiple emoji'
          assert len(r.split())<=40,'reply over 40 words'
          low=r.lower()
          assert not any(b in low for b in BANNED),'banned assistant phrase/name'
        norm=[re.sub(r'[^a-z0-9 ]',' ',r.lower()).split() for r in replies]
        phrases=set()
        for words in norm:
          for j in range(len(words)-4):
            ph=tuple(words[j:j+5]); assert ph not in phrases,'repeated five-word phrase'; phrases.add(ph)
        for a in range(len(replies)):
          for b in range(a):
            assert difflib.SequenceMatcher(None,replies[a].lower(),replies[b].lower()).ratio()<=.8, f'reply {a+1} too similar to reply {b+1}'
        pet=re.search(r'pet_name:\s*([^|]+)',persona).group(1).strip().lower()
        mentions=sum(bool(re.search(r'\b'+re.escape(pet)+r'\b',r.lower())) for r in replies) if pet!='none' else 0
        assert mentions<=len(replies)/3, f'too many pet names ({mentions})'
        if friend: assert mentions==0,'pet name in friends-only'
      except Exception as e: failures.append(f'{where}: {e}')
    return total,failures
if __name__=='__main__':
    paths=[pathlib.Path(x) for x in sys.argv[1:]] or [ROOT/'data/synth/long-0001.jsonl']
    allfail=[]; total=0
    for p in paths:
      n,f=check_file(p); total+=n; allfail+=f; print(f'{p}: {n-len(f)}/{n} passed')
    if allfail:
      print('\n'.join(allfail)); sys.exit(1)
