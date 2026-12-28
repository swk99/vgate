"""Replay locally sanitized, ordered requests. Never contacts a remote host."""
import csv,sys,json
from collections import Counter
from gate import START, step, TAU, symbol

def replay(rows):
    state={}
    counts=Counter()
    first={}
    for row in rows:
        sid=row['session']
        i,v=state.get(sid,(0,START))
        if not sid or int(row['seq'])!=i+1:
            raise ValueError('missing, duplicate or out-of-order request')
        x=symbol(row['method'],row['path'])
        v=step(v,x)
        state[sid]=(i+1,v)
        if v[-1]>=TAU:
            first.setdefault(sid,i+1)
        counts['blocked' if sid in first else 'allowed']+=1
    return dict(counts=counts,sessions=len(state),first_block=first)

if __name__=='__main__':
    with open(sys.argv[1],encoding='utf-8-sig',newline='') as src:
        print(json.dumps(replay(csv.DictReader(src)),indent=2))
