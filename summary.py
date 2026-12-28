"""Compile the reachable DFA, minimize it, then close S predicates under preimages."""
from gate import START, step, TAU, ABC

def compile_dfa():
    states = [START]
    ids = {START: 0}
    rows = []
    for v in states:
        row = []
        for x in ABC:
            w = None if v is None else step(v, x)
            if w and w[-1] >= TAU:
                w = None
            if w not in ids:
                ids[w] = len(states)
                states.append(w)
            row.append(ids[w])
        rows.append(row)
    labels = [int(v is None) for v in states]
    while True:
        groups = {}
        new = []
        for i, row in enumerate(rows):
            key = (labels[i], tuple(labels[j] for j in row))
            new.append(groups.setdefault(key, len(groups)))
        if new == labels:
            break
        labels = new
    table = [[labels[j] for j in rows[labels.index(i)]] for i in range(len(groups))]
    return table, labels[ids[None]], len(states)

DFA, BLOCK, N = compile_dfa()
BASE = sum(1 << i for i,r in enumerate(DFA) if r[ABC.index('S')] == BLOCK)

def pre(mask, x):
    return sum(1 << i for i,r in enumerate(DFA) if (mask >> r[x]) & 1)

MASKS = [BASE]
PRE = []
for m in MASKS:
    row = []
    for j in range(4):
        a = pre(m,j)
        if a not in MASKS:
            MASKS.append(a)
        row.append(MASKS.index(a))
    PRE.append(row)

def state(seq, q=0):
    for x in seq:
        q = DFA[q][ABC.index(x)]
    return q

def encode(g):
    i = 0
    for x in reversed(g):
        i = PRE[i][ABC.index(x)]
    return i

def classify(q,i):
    return bool(MASKS[i] & (1 << q))

def counts():
    s = {0}
    for _ in range(21):
        yield len(s)
        s = {j for i in s for j in PRE[i]}

if __name__ == '__main__':
    print(N, len(DFA), len(MASKS), list(counts()))
