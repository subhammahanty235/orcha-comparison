"""Validate JSONL structure, per-chat style, and corpus-level uniqueness."""
import datetime,difflib,json,pathlib,re,sys
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'data'));import build
DAYS=['mon','tue','wed','thu','fri','sat','sun']; EMOJI=re.compile('[\U0001F300-\U0001FAFF\U00002600-\U000027BF]')
BANNED=['as an ai language model',"i'm a real person","i'm human",'not an ai','not an app','openai','gpt','chatgpt','qwen','alibaba','claude','anthropic','llama','meta','google','gemini','language model','chatbot']
HI=set('haan nahi kya kyun kaise kab kahan ka ki ke ko se mein me par aur ya toh bhi abhi phir bas bahut bohot thoda thodi zyada tum tu main mai mujhe mera meri mere tera teri tumhara tumhari ho hai hain tha thi the hoga hogi kar karo karna kiya rahe rahi raha gayi gaya gaye lo lelo mat acha achha accha yaar na wala wali wale lagta lagti batao bolo chalo dekho mil aaj kal raat din ghar khana kha paani dil baat thak thaki so sona sone pyaar yaad pasand samajh sun suno sach acchi achhi bura buri theek bilkul ab idhar udhar saath khush pareshan mazaak dost doston aayi aaya aane ja jao jaana karungi karunga rahungi ruko pehle baad waqt der jaldi neend soyi soya uth utho khaya khayi piya piyo dekh dekha lekin kyunki isliye agar jab tab itna itni itne kuch sab koi kaafi chhota chhoti'.split())
HI.update('hona zaroori apna apni apne naam seedha badhiya badiya pe khade khadi khada rehke rehna ghurte ghur tak wahi banayi banaya banaya banane khola kholo banaye bana paani saans ungliyan garam mat platform ghurte rakh rakho rakhna rakhke rakhte le lena le lo karle karlo kar lena kar lo karwa diya kar diya kiya gayi gaya gaye hui hua hue hote hoti hota baat baatein shuru shuruat samjho samjha samjhi samajh pehle aage paas door andar bahar upar neeche paas wali wala wale jaisa jaisi jaise kis kisi kaise kaisa kaisi kaunsa kaunsi kaun kitna kitni kitne jo jis jiske jisko jiski unhe unko unka unki unke us usme usmein uska uski usko usse usne ise iske iski isko yeh ye woh wahi apne aap khud thand thandi garam dheere dheere aaram araam halka halki halka sa heavy pareshan akela akeli udaas khush ghabrahat ghabra ghabrao sambhal sambhalo sambhaal sambhaalo theek thik sahi galat mushkil asaan aasaan zarurat zaroorat chahiye chahoge chahogi chaha pasand pasandida lag lagta lagti lage lagna lag gaya lag gayi lag gaye aata aati aaye aaya jaa jaaunga jaungi jaoge jaayega jayega jaayegi jayegi chale chalo chali chala chalte chalna ruk rukna ruko uth utho uthna utna nikal nikalna nikla nikli nikle bhejna bhejo likhna likho likh diya padhna padho padha padhai khaya khayi khane pi piya peena bolo bol bolna batana batao batao bata tha thi the hogi hoga hoon ho hai hain tha thi he bhi ab abhi tab kabhi kab na toh to aur ya lekin par varna isliye kyunki agar jab jahan wahan kahan idhar udhar upar neeche seedha ulta pehle baad baadmein saath saathmein beech taraf taraf se tak takka khud apne apna ek do teen chaar paanch chhe saat aath das thoda thodi zyada bahut bohot kaafi kam poora poori poore sab sabhi koi kuchh kuch itna itni itne dono aadha aadhi aadhe extra apni taraf se mehnat darr dar laga samasya jagah ghar flat kamra sheher shehar nayi naya naye purana purani purane mila mile milti milta milkar milna dekha dekhi dekh liya dekhna suna sunna suno suna sunke kahani baat chai coffee khana khana khaya roti chawal dal sabzi sabji nashta lunch dinner kaam kaam se office meeting review paper pariksha exam kal aaj raat subah shaam din dopahar dupehar waqt samay der jaldi abhi tak pehle baad mein turant bas zara thoda na hi nahi haan han accha achha acha sahi bilkul zaroor pakka shayad waise arre arey yaar dost dostana mazaak hasi hansi rona rona aisa aise aisi waisa waise waise hi phir dobara abhi bhi saath mein pichle agla agle agli aglaa puri'.split())


def norm(s): return re.sub(r'[^a-z0-9 ]',' ',s.lower()).split()
def load(p): return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
def parse_time(s):
 m=re.search(r'^time: (mon|tue|wed|thu|fri|sat|sun) (\d\d):(\d\d), (.+)$',s,re.M);assert m,'bad/missing time'
 d,h,mi,p=m.group(1),int(m.group(2)),int(m.group(3)),m.group(4);exp='late night' if h<5 else 'early morning' if h<8 else 'morning' if h<12 else 'afternoon' if h<17 else 'evening' if h<21 else 'night';assert p==exp,'part of day mismatch';return DAYS.index(d),h*60+mi
def validate_dates(ctx, current):
 for when,wd,dd,mon in re.findall(r'\b(tomorrow|yesterday|\d+ days ago|in \d+ days) \((mon|tue|wed|thu|fri|sat|sun) (\d{1,2}) (nov|dec)\)',ctx):
  delta=1 if when=='tomorrow' else -1 if when=='yesterday' else -int(when.split()[0]) if when.endswith('days ago') else int(when.split()[1])
  target=current+datetime.timedelta(days=delta)
  assert target.year==2026 and target.weekday()==DAYS.index(wd) and target.day==int(dd) and target.strftime('%b').lower()==mon,'dates weekday/calendar mismatch'

def check(paths):
 banned=build.eval_messages();valid=set()
 cards={x['id']:x for x in load(ROOT/'data/synth/cards.jsonl')}
 for c in load(ROOT/'data/valid.jsonl'):
  m=re.search(r'name:\s*([a-z]+)',c['messages'][0]['content']);valid.add(m.group(1)) if m else None
 allc=[];ids=set();err=[]
 for p in paths:
  for n,line in enumerate(p.read_text().splitlines(),1):
   if not line.strip():continue
   c=json.loads(line);allc.append(c);mid=c.get('meta',{}).get('id','?');where=f'{p.name}:{n} ({mid})';ms=c.get('messages',[])
   try:
    build.check(c,where,banned);assert mid not in ids,'duplicate id';ids.add(mid);assert re.fullmatch(r'syn-\d{4}',mid),'bad id'
    assert 100<=sum(x['role'] in ('user','assistant') for x in ms)<=140,'100-140 conversational messages required'
    persona=ms[0]['content'];name=re.search(r'name:\s*([a-z]+)',persona).group(1);assert name not in valid,'persona name in valid'
    friend='relationship: friends only' in persona;lang=re.search(r'language:\s*(english|hinglish|both)',persona).group(1);pet=re.search(r'pet_name:\s*([^|]+)',persona).group(1).strip().lower()
    card=cards[mid];startdate=datetime.date.fromisoformat(card['day'].split()[1]);startday=DAYS.index(card['day'].split()[0])
    replies=[];users=[];clocks=[];contexts=[];i=1
    while i<len(ms):
     if ms[i]['role']=='user':
      assert i+2<len(ms) and ms[i+1]['role']=='system' and ms[i+2]['role']=='assistant','context missing'
      ctx=ms[i+1]['content'];users.append(ms[i]['content']);clocks.append(parse_time(ctx));contexts.append(ctx);replies.append(ms[i+2]['content']);i+=3
     else:i+=1
    assert ms[-1]['role']=='assistant'
    for (d0,t0),(d1,t1) in zip(clocks,clocks[1:]):assert (d1==d0 and t1>=t0) or (d1==(d0+1)%7 and t1<t0),'clock backwards/weekday wrong'
    had_dates=had_facts=False
    for ctx,(wd,minutes) in zip(contexts,clocks):
     curdate=startdate+datetime.timedelta(days=(wd-startday)%7)
     assert DAYS[curdate.weekday()]==DAYS[wd],'time weekday disagrees with scenario calendar'
     has_dates=any(x.startswith('dates: ') for x in ctx.splitlines());has_facts=any(x.startswith('facts: ') for x in ctx.splitlines())
     if had_dates: assert has_dates,'dates context not carried into later blocks'
     if had_facts: assert has_facts,'facts context not carried into later blocks'
     if has_dates:validate_dates(ctx,curdate)
     had_dates|=has_dates;had_facts|=has_facts
    ratios=[]
    for r in replies:
     assert len(r.splitlines())<=(3 if c['meta']['kind']=='support' else 2),'too many bubbles';assert len(EMOJI.findall(r))<=1,'multiple emoji';assert len(r.split())<=40,'reply too long';low=r.lower();assert not any(x in low for x in BANNED),'banned phrase';assert ';' not in r,'semicolon';assert not re.search(r'\byou(?:r|re|ve)?\b',r,re.I),'use u/ur, not you';assert not re.search('[A-Z]',r),'uppercase in reply';assert 'text-hug' not in low and 'story' not in low,'fiction/chat framing banned'
     if lang=='hinglish':
      w=norm(r);ratios.append(sum(x in HI for x in w)/max(1,len(w)))
    if lang=='hinglish':assert sum(ratios)/len(ratios)>=.50,'Hinglish mostly English'
    assert pet=='none' or sum(bool(re.search(r'\b'+re.escape(pet)+r'\b',r.lower())) for r in replies)<=len(replies)/3,'pet-name overuse'
    if friend:assert pet=='none' and not any(re.search(r'\b(jaan|baby|babe|sweetheart|kiss|cuddle|miss u|miss you)\b',r.lower()) for r in replies),'romance in friends-only'
    spans=set()
    for r in replies:
     w=norm(r)
     for j in range(len(w)-4):q=tuple(w[j:j+5]);assert q not in spans,'repeated five-word phrase';spans.add(q)
    for a in range(len(replies)):
     for b in range(a):assert difflib.SequenceMatcher(None,replies[a].lower(),replies[b].lower()).ratio()<=.8,'similar replies within chat'
    affection_rx=r'\b(love|miss|kiss|kisses|hug|hugs|good ?night|gn'+(r'|'+re.escape(pet) if pet!='none' else '')+r')\b'
    affection=sum(bool(re.search(affection_rx,r.lower())) for r in replies)
    imperative=re.compile(r'^(?:ab |bas )?(?:take|text|call|eat|drink|go|get|keep|put|leave|ask|tell|send|try|wear|check|write|set|pack|use|wait|come|sit|sleep|rest|batao|dekho|kar|kha|pee|rakh|le|jao|bolo|pooch|likh|nikal|ruk|so|uth|chhod)\b',re.I)
    advice=sum(bool(imperative.search(r.strip())) for r in replies)
    print(f'  {mid}: affection {affection}/{len(replies)}; advice {advice}/{len(replies)} ({advice/len(replies):.0%})')
   except Exception as e:err.append(f'{where}: {e}')
 reply_owner={};user_owner={};six={};flat=[]
 for c in allc:
  mid=c['meta']['id']
  for m in c['messages']:
   if m['role']=='assistant':
    k=' '.join(norm(m['content']));flat.append(k)
    if k in reply_owner and reply_owner[k]!=mid:err.append(f'{mid}: assistant reply reused from {reply_owner[k]}')
    reply_owner[k]=mid;w=norm(m['content'])
    for j in range(len(w)-5):six.setdefault(tuple(w[j:j+6]),set()).add(mid)
   elif m['role']=='user' and len(norm(m['content']))>3:
    k=' '.join(norm(m['content']))
    if k in user_owner and user_owner[k]!=mid:err.append(f'{mid}: user message reused from {user_owner[k]}')
    user_owner[k]=mid
 for q,owners in six.items():
  if len(owners)>3:err.append(f'six-word phrase across {len(owners)} chats: {" ".join(q)}')
 ratio=len(set(flat))/max(1,len(flat))
 if ratio<=.97:err.append(f'distinct-reply ratio {ratio:.4f} <= .97')
 return len(allc),err,ratio
if __name__=='__main__':
 ps=[pathlib.Path(x) for x in sys.argv[1:]] or sorted((ROOT/'data/synth').glob('long-*.jsonl'));n,e,r=check(ps);print(f'{n} chats; distinct-reply ratio {r:.4f}');print('\n'.join(e));sys.exit(bool(e))
