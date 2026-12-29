"""Replay public session logs through the VGate policy. Aggregates only, no rows are written.

python public/replay_public.py otto FILE.jsonl... --out public/results
The mapping and the metrics are fixed in public/PROTOCOL.md.
"""
import argparse, csv, gzip, json, os, sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from math import log2
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from gate import ABC
from summary import DFA, BLOCK, MASKS, PRE

GAPS=(1,2,4,8,16,32,64)
LAGS=(1,5,30,60,300)            # seconds of log delay
IDLE=1800                       # seconds, for the 30-minute variant
N,R,A,S=range(4)
CAP=64                          # possible sets are constant well before this length

def _hold():
    """hold[bit][q][d]: can the decision on S still go both ways? bit None/0/1 is the A hint."""
    ends=[MASKS[0]>>i&1 for i in range(len(DFA))]
    out={None:[],0:[],1:[]}
    for q in range(len(DFA)):
        sets={(q,0)}
        rows={None:[],0:[],1:[]}
        for d in range(CAP+1):
            for bit in rows:
                rows[bit].append(len({ends[s] for s,a in sets if bit is None or a==bit})==2)
            sets={(DFA[s][x],a or x==A) for s,a in sets for x in range(4)}
        for bit in rows:
            out[bit].append(rows[bit])
    return out
HOLD=_hold()

def _powers():
    """POW[x][k][i]: class i after folding k more x. Constant from k=CAP on, checked here."""
    out=[]
    for x in range(4):
        rows=[list(range(len(PRE)))]
        for _ in range(CAP+1):
            rows.append([PRE[i][x] for i in rows[-1]])
        if rows[CAP]!=rows[CAP+1]:
            raise AssertionError('CAP too small')
        out.append(rows[:-1])
    return out
POW=_powers()

def decide_point(c,q,seq,a,b,first,count,ref):
    """One S at b; seq[a:b] is missing and q is the state before it.

    first[i] is the start of the run of equal symbols holding i, and count[x][i] the
    number of x before i, so long gaps cost one step per run.
    """
    d=b-a
    i=0
    e=b
    while e>a:
        f=max(a,first[e-1])
        i=POW[seq[f]][min(e-f,CAP)][i]
        e=f
    stale=MASKS[0]>>q&1
    k=min(d,CAP)
    c['n']+=1
    c['ref_block']+=ref
    c['stale_false_allow']+=ref and not stale
    c['stale_false_block']+=stale and not ref
    c['hold_none']+=HOLD[None][q][k]
    c['hold_one_bit']+=HOLD[int(count[A][b]>count[A][a])][q][k]
    c['summary_mismatch']+=(MASKS[i]>>q&1)!=ref
    c['raw_bytes']+=(d+3)//4
    c['raw_over_1_byte']+=d>4
    c['gap_events']+=d
    for x in range(4):
        c['gap_'+ABC[x]]+=count[x][b]-count[x][a]
    return i

def replay(seq,ts,out):
    """seq: symbol indexes in order; ts: seconds."""
    g=out['session']
    g['sessions']+=1
    g['events']+=len(seq)
    for x in seq:
        g['ev_'+ABC[x]]+=1
    out['length'][len(seq)]+=1
    states=[0]
    for x in seq:
        states.append(DFA[states[-1]][x])
    blocked=states[-1]==BLOCK
    has_s=S in seq
    g['with_S']+=has_s
    g['blocked']+=blocked
    g['blocked_with_S']+=blocked and has_s
    if blocked and states[states.index(BLOCK)-1] is not None:
        g['blocked_first_by_'+ABC[seq[states.index(BLOCK)-1]]]+=1
    if not has_s:
        return
    at=seq.index(S)
    first=[]
    count=[[0] for _ in range(4)]
    for i,x in enumerate(seq):
        first.append(first[-1] if i and seq[i-1]==x else i)
        for y in range(4):
            count[y].append(count[y][-1]+(x==y))
    lo=[0]*len(LAGS)
    live=True
    for i,x in enumerate(seq):
        if x!=S:
            continue
        ref=int(states[i+1]==BLOCK)
        scopes=('first','live','all') if i==at else ('live','all') if live else ('all',)
        for scope in scopes:
            out['points'][scope]+=1
            out['points'][scope+'_blocked']+=ref
        for d in GAPS:
            if i>=d:
                for scope in scopes:
                    j=decide_point(out[scope,'d',d],states[i-d],seq,i-d,i,first,count,ref)
                    if scope in ('first','live'):
                        out['classes_'+scope,'d',d][j]+=1
        for k,lag in enumerate(LAGS):
            while lo[k]<i and ts[lo[k]]<ts[i]-lag:
                lo[k]+=1
            a=lo[k]
            for scope in scopes:
                c=out[scope,'lag',lag]
                if a==i:                       # nothing is missing
                    c['empty']+=1
                    continue
                j=decide_point(c,states[a],seq,a,i,first,count,ref)
                if scope in ('first','live'):
                    out['classes_'+scope,'lag',lag][j]+=1
                    out['gaplen_'+scope,lag][min(i-a,1000)]+=1
        if ref:
            live=False

def fresh():
    keys=['session','length','points']+[(s,k,v) for s in ('first','live','all','classes_first','classes_live') for k,vs in (('d',GAPS),('lag',LAGS)) for v in vs]+[(s,v) for s in ('gaplen_first','gaplen_live') for v in LAGS]
    return {v:{k:Counter() for k in keys} for v in ('published','idle30')}

def feed(events,out):
    """events: ordered (symbol index, seconds, request key). Same key in a row is one request."""
    seq,ts,last=[],[],None
    for x,t,key in events:
        if key is None or key!=last:
            seq.append(x)
            ts.append(t)
        last=key
    if not seq:
        return
    replay(seq,ts,out['published'])
    a=0
    for i in range(1,len(seq)+1):
        if i==len(seq) or ts[i]-ts[i-1]>IDLE:
            replay(seq[a:i],ts[a:i],out['idle30'])
            a=i

def merge(a,b):
    for v in b:
        for k in b[v]:
            a[v][k].update(b[v][k])

# ---- loaders: each yields chunks, and a worker turns a chunk into counters ----
OTTO={'clicks':R,'carts':A,'orders':S}
def otto_chunk(lines):
    out=fresh()
    for line in lines:
        # Items ordered or added in one action share type and timestamp.
        feed([(OTTO[e['type']],e['ts']/1000,(e['type'],e['ts'])) for e in json.loads(line)['events']],out)
    return out

def otto_read(path):
    with open(path,'rb') as f:
        while lines:=f.readlines(1<<24):
            yield lines

ROCKET={'view':R,'addtocart':A,'transaction':S}
def rocket_read(path):
    users={}
    with open(path,newline='') as f:
        for n,r in enumerate(csv.DictReader(f)):
            t=int(r['timestamp'])
            tx=r['transactionid']
            users.setdefault(r['visitorid'],[]).append(
                (t,n,ROCKET[r['event']],('t',tx) if tx else (r['event'],t)))
    chunk=[]
    for u in users.values():
        u.sort(key=lambda e:e[:1])     # stable: file order breaks ties
        chunk.append([(x,t/1000,k) for t,_,x,k in u])
        if len(chunk)==20000:
            yield chunk
            chunk=[]
    if chunk:
        yield chunk

def events_chunk(chunk):
    out=fresh()
    for ev in chunk:
        feed(ev,out)
    return out

# AWS API calls on the public flaws.cloud account. Symbols by action name only.
IDENTITY={'AssumeRole','AssumeRoleWithSAML','AssumeRoleWithWebIdentity','GetSessionToken',
          'GetFederationToken','ConsoleLogin','SwitchRole'}
SECRET_READS={'GetObject','GetSecretValue','GetParameter','GetParameters','GetParametersByPath',
              'GetPasswordData','Decrypt'}
READS=('List','Describe','Get','Head','Lookup','Search','BatchGet','Simulate','Generate')
def aws_symbol(name):
    if name in IDENTITY:
        return A
    if name=='GetCallerIdentity':
        return N
    if name not in SECRET_READS and name.startswith(READS):
        return R
    return S

def flaws_read(path):
    """path: folder with the unpacked *.json.gz files. One chunk per group of callers."""
    callers={}
    files=sorted(Path(path).rglob('*.json.gz'))
    with ProcessPoolExecutor() as pool:
        for rows in pool.map(flaws_file,files):
            for ip,*e in rows:
                callers.setdefault(ip,[]).append(e)
    chunk=[]
    for u in callers.values():
        u.sort(key=lambda e:e[0])      # one-second resolution, file order breaks ties
        chunk.append([(x,t,None) for t,x in u])
    yield chunk

def flaws_file(path):
    from datetime import datetime
    with gzip.open(path) as f:
        return [(e['sourceIPAddress'],datetime.fromisoformat(e['eventTime']).timestamp(),
                 aws_symbol(e['eventName'])) for e in json.load(f)['Records']
                if e['userIdentity'].get('type')!='AWSService'
                and not e['sourceIPAddress'].endswith('.amazonaws.com')]

LOADERS={'otto':(otto_read,otto_chunk),'retailrocket':(rocket_read,events_chunk),
         'flaws':(flaws_read,events_chunk)}

def entropy(c):
    n=sum(c.values())
    return -sum(v/n*log2(v/n) for v in c.values()) if n else None

def quant(c,p):
    n=sum(c.values())
    acc=0
    for k in sorted(c):
        acc+=c[k]
        if acc>=p*n:
            return k

def report(name,total,out):
    out=Path(out)
    out.mkdir(parents=True,exist_ok=True)
    rows,sess=[],[]
    for v,t in total.items():
        g=t['session']
        sess.append(dict(dataset=name,variant=v,**{k:g[k] for k in ('sessions','events','ev_N','ev_R','ev_A','ev_S','with_S','blocked','blocked_with_S','blocked_first_by_N','blocked_first_by_R','blocked_first_by_A','blocked_first_by_S')},
            length_p50=quant(t['length'],.5),length_p90=quant(t['length'],.9),length_p99=quant(t['length'],.99),length_max=max(t['length']),**{k:t['points'][k] for k in ('first','first_blocked','live','live_blocked','all','all_blocked')}))
        for scope in ('first','live','all'):
            for kind,vals in (('d',GAPS),('lag',LAGS)):
                for x in vals:
                    c=t[scope,kind,x]
                    r=dict(dataset=name,variant=v,scope=scope,kind=kind,value=x)
                    r.update({k:c[k] for k in ('n','empty','ref_block','stale_false_allow','stale_false_block','hold_none','hold_one_bit','summary_mismatch','raw_bytes','raw_over_1_byte','gap_events','gap_N','gap_R','gap_A','gap_S')})
                    cl=t['classes_'+scope,kind,x] if scope!='all' else Counter()
                    r['classes_seen']=len(cl) or None
                    r['class_entropy_bits']=entropy(cl)
                    gl=t['gaplen_'+scope,x] if scope!='all' and kind=='lag' else Counter()
                    for q in (.5,.9,.99):
                        r[f'gap_p{int(q*100)}']=quant(gl,q)
                    r['gap_max']=max(gl,default=None)
                    rows.append(r)
    for what,data in (('sessions',sess),('decisions',rows)):
        with open(out/f'{name}-{what}.csv','w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=data[0])
            w.writeheader()
            w.writerows(data)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('dataset',choices=LOADERS)
    p.add_argument('files',nargs='+')
    p.add_argument('--out',default='public/results')
    p.add_argument('--name')
    p.add_argument('--workers',type=int,default=os.cpu_count())
    a=p.parse_args()
    read,work=LOADERS[a.dataset]
    total=fresh()
    with ProcessPoolExecutor(a.workers) as pool:
        pending=[]
        for path in a.files:
            for chunk in read(path):
                pending.append(pool.submit(work,chunk))
                if len(pending)>=2*a.workers:
                    merge(total,pending.pop(0).result())
        for f in pending:
            merge(total,f.result())
    report(a.name or a.dataset,total,a.out)
    bad=sum(t[k]['summary_mismatch'] for t in total.values() for k in t if k[0] in ('first','live','all'))
    print('summary mismatches',bad)
    if bad:
        raise SystemExit(1)

if __name__=='__main__':
    main()
