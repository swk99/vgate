"""Second implementation for a few counts: own parser and the score recursion of gate.py.

It imports neither replay_public nor summary. Compare with scope `live`, variant `published`.
usage: check_public.py r events.csv | check_public.py o sessions.jsonl FIRST_N_SESSIONS
"""
import sys,json,csv,itertools
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from gate import run,decide,TAU
from functools import lru_cache
@lru_cache(None)
def hold(q,d): return decide(['?']*d+['S'],q)=='HOLD'
def otto(p,n):
    for l in itertools.islice(open(p),n):
        prev=None;s='';t=[]
        for e in json.loads(l)['events']:
            k=(e['type'],e['ts'])
            if k!=prev: s+={'c':'R','a':'A','o':'S'}[{'clicks':'c','carts':'a','orders':'o'}[e['type']]];t.append(e['ts'])
            prev=k
        yield s,t
def rocket(p):
    d={}
    for r in csv.DictReader(open(p)): d.setdefault(r['visitorid'],[]).append((int(r['timestamp']),r['event'],r['transactionid']))
    for u in d.values():
        u.sort(key=lambda x:x[0]);prev=None;s='';t=[]
        for a,e,x in u:
            k=(e,x or a)
            if k!=prev: s+=dict(view='R',addtocart='A',transaction='S')[e];t.append(a)
            prev=k
        yield s,t
src=rocket(sys.argv[2]) if sys.argv[1]=='r' else otto(sys.argv[2],int(sys.argv[3]))
B=lambda w:run(w)[-1]>=TAU
c=dict.fromkeys('sessions blocked live live_blocked d2n d2fa d2fb d2hold l60n l60empty l60fa l60hold'.split(),0)
for s,t in src:
    c['sessions']+=1;
    if len(s)>=9 or 'S' in s: c['blocked']+=B(s)
    for i,x in enumerate(s):
        if x!='S':continue
        ref=B(s[:i+1]);c['live']+=1;c['live_blocked']+=ref
        if i>=2:
            c['d2n']+=1;st=B(s[:i-2]+'S');c['d2fa']+=ref and not st;c['d2fb']+=st and not ref;c['d2hold']+=hold(run(s[:i-2]),2)
        g=sum(t[i]-60000<=y for y in t[:i])
        if g:
            c['l60n']+=1;st=B(s[:i-g]+'S');c['l60fa']+=ref and not st;c['l60hold']+=hold(run(s[:i-g]),g)
        else:c['l60empty']+=1
        if ref:break
print(c)
