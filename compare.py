"""Exact small-gap oracle. All decisions are relative to the fixed reference."""
from functools import cache
from itertools import product
from collections import Counter
import csv
from bench import sessions
from gate import ABC,run,TAU

MODES=('none','no_A_only','contains_A','last_A','gap_S')

@cache
def words(n):
    return tuple(map(''.join,product(ABC,repeat=n)))

def hint(mode,g):
    if mode=='contains_A': return 'A' in g
    if mode=='last_A': return g[-1]=='A'
    if mode=='gap_S': return run(g+'S')[-1]>=TAU
    raise ValueError(mode)

@cache
def mask(n,mode,value):
    return sum(1<<i for i,w in enumerate(words(n)) if
               (w[mode] if isinstance(mode,int) else hint(mode,w))==value)

@cache
def blocks(v,n):
    return sum(1<<i for i,w in enumerate(words(n)) if run(w+'S',v)[-1]>=TAU)

def check(v,g,mode):
    n=len(g)
    pool=(1<<len(words(n)))-1
    if mode=='no_A_only':
        if 'A' not in g:
            pool=mask(n,'contains_A',False)
    elif mode!='none':
        pool=mask(n,mode,hint(mode,g))
    b=blocks(v,n)
    for k in range(n+1):
        if not pool: raise AssertionError('inconsistent hint')
        if pool & b in (0,pool):
            return bool(pool & b),k
        if k<n:
            pool &= mask(n,-1-k,g[-1-k])
    raise AssertionError('unresolved')

def experiment(seed,d):
    counts={m:Counter() for m in MODES}
    for _,s in sessions(4000,seed):
        v,g=run(s[:-1-d]),s[-1-d:-1]
        ref=run(s)[-1]>=TAU
        for m,c in counts.items():
            block,k=check(v,g,m)
            c.update(reads=k,initial_hold=int(k>0),initial_allow=int(k==0 and not block),
                     initial_block=int(k==0 and block),errors=int(block!=ref),full_reads=len(g))
    for m,c in counts.items():
        if c['errors']: raise AssertionError(c)
        yield dict(seed=seed,max_gap=d,mode=m,**c)

if __name__=='__main__':
    rows=[r for seed in (42,*range(10)) for d in (2,4) for r in experiment(seed,d)]
    with open('results.csv','w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for d in (2,4):
        for m in MODES:
            rr=[r['reads'] for r in rows if r['max_gap']==d and r['mode']==m]
            print(d,m,rr[0],sum(rr[1:])/10,min(rr[1:]),max(rr[1:]))
