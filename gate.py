"""Integer max-plus sequence classifier. No training or online adaptation."""
from math import inf

ABC = 'NRAS'  # ordinary, catalogue, identity, sensitive
START = (0, -inf, -inf, -inf)
TAU = 9

def step(v, x):
    if x not in ABC or len(x)!=1:
        raise ValueError('unknown symbol')
    b, r, a, peak = v
    # One transition per event. The fourth coordinate retains peak evidence.
    return (b, max(b + (3 if x=='R' else -3), r + (1 if x=='R' else -1)),
            max(b + (2 if x=='A' else -4), r + (3 if x=='A' else -2),
                a + (1 if x=='A' else -1)),
            max(peak, a + (4 if x=='S' else -3)))

def run(seq, v=START):
    for x in seq:
        v=step(v,x)
    return v

def bounds(seq, v=START, tight=False):
    """? is one known missing position. Optional exact lower frontier."""
    low=[v]
    hi=v
    for x in seq:
        choices=ABC if x=='?' else (x,)
        hi=tuple(map(max,zip(*(step(hi,y) for y in choices))))
        rows={step(u,y) for u in low for y in choices}
        if tight:
            low=[u for u in rows if not any(w!=u and all(i<=j for i,j in zip(w,u)) for w in rows)]
        else:
            low=[tuple(map(min,zip(*rows)))]
    return min(u[-1] for u in low),hi[-1]

def decide(seq, v=START, tight=False, tau=TAU):
    lo,hi=bounds(seq,v,tight)
    return 'BLOCK' if lo>=tau else 'ALLOW' if hi<tau else 'HOLD'

ROUTES={('GET','/catalog'):'R', ('POST','/identity'):'A',
        ('POST','/export'):'S', ('GET','/'):'N'}

def symbol(method,path):
    return ROUTES[(method,path.partition('?')[0])]

def resolve(v, gaps, current, fetch, newest=True):
    """fetch(i) reads the i-th missing event from an authoritative snapshot."""
    if gaps < 0 or current not in tuple(ABC):
        raise ValueError('invalid suffix')
    tail=['?']*gaps+[current]
    reads=0
    while True:
        result=decide(tail,v)
        if result!='HOLD':
            return result,reads
        i=(gaps-1-tail[:-1][::-1].index('?')) if newest else tail.index('?')
        try:
            x=fetch(i)
        except (TimeoutError, LookupError, ConnectionError):
            return 'HOLD',reads
        if x not in tuple(ABC):
            return 'HOLD',reads
        tail[i]=x
        reads+=1
