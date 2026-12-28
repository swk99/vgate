"""Independent synthetic sessions, one decision at the final operation."""
import random, json, sys, csv, hashlib

from time import perf_counter_ns
from collections import Counter
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from gate import *

def sessions(n,seed):
    rng=random.Random(seed)
    for i in range(n):
        label=i%2
        # Scenario assigned before requests. Overlap is deliberate.
        seq=''
        for phase in ('R','A'):
            pool='NNNNRA' if not label else 'NNRA'
            seq+=''.join(rng.choices(pool,k=rng.randint(1,6)))
            if rng.random() < (.8 if label else .25):
                seq+=phase
        yield label,seq+'S'

def evaluate(n=4000):
    data=list(sessions(n,42))
    out={}
    for lag in (0,1,2,4):
        counts=Counter()
        times=[]
        for label,s in data:
            d=min(lag,len(s)-1)
            v=run(s[:len(s)-1-d])
            tail='?'*d+s[-1]
            ref=run(s)[-1]>=TAU
            stale=step(v,s[-1])[-1]>=TAU
            t=perf_counter_ns()
            decision=decide(tail,v)
            times.append(perf_counter_ns()-t)
            counts['available_records']+=d
            for newest in (True,False):
                tag='recent' if newest else 'oldest'
                action,reads=resolve(v,d,s[-1],s[-1-d:-1].__getitem__,newest)
                counts[tag+'_reads']+=reads
                counts[tag+'_errors']+=action!=('BLOCK' if ref else 'ALLOW')
            exact=decide(tail,v,True)
            counts['hold']+=decision=='HOLD'
            counts['tight_hold']+=exact=='HOLD'
            counts['stale_disagreement']+=ref!=stale
            counts['stale_false_allow_vs_full']+=ref and not stale
            for action in (decision,exact):
                counts['wrong_certificates']+=action!='HOLD' and (action=='BLOCK')!=ref
            for name,block in [('full',ref),('stale',stale),('deny_on_hold',decision!='ALLOW'),
                               ('single_S',s[-1]=='S'),('count',s.count('A')+s.count('R')>=4)]:
                counts[name+('_TP' if label else '_FP')]+=block
        if counts['wrong_certificates']:
            raise AssertionError(counts)
        out[lag]={**counts,'bounds_p99_us':sorted(times)[(99*n-1)//100]/1000}
    return dict(n=n,seed=42,per_class=n//2,missing=out)

def shard(rows):
    states={}
    for key,x in rows:
        states[key]=step(states.get(key,START),x)
    return states

def replay(path,workers=3):
    p=Path(path)
    files=sorted(p.rglob('BitcoinS2S.tsv')) if p.is_dir() else [p]
    if not files or workers<1:
        raise ValueError('check input and worker count')
    rows=[]
    for j,f in enumerate(files):
        with f.open(encoding='utf-8-sig') as src:
            for i,r in enumerate(csv.DictReader(src,delimiter='\t')):
                key=(j,int(r['Source']))
                x=ABC[int(hashlib.sha256(str(r['Target']).encode()).hexdigest()[:8],16)%4]
                rows.append((int(r['BlockHeight']),j,i,key,x))
    events=[(k,x) for _,_,_,k,x in sorted(rows)]
    if not events:
        raise ValueError('empty input')
    partitions=[[] for _ in range(workers)]
    for k,x in events:
        partitions[hash(k)%workers].append((k,x))
    with ProcessPoolExecutor(workers) as pool:
        result={k:v for part in pool.map(shard,partitions) for k,v in part.items()}
    if result!=shard(events):
        raise AssertionError('state mismatch')
    return dict(files=len(files),edges=len(rows),keys=len(result),
                max_per_key=max(Counter(k for k,x in events).values()),
                partition_sizes=list(map(len,partitions)),equal=True)

if __name__=='__main__':
    output=evaluate()
    if len(sys.argv)>1:
        output['eba']=replay(sys.argv[1])
    print(json.dumps(output,indent=2))
