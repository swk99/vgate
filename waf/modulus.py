"""Exact length-context costs for a finite deterministic output machine."""
from math import gcd

from gate import ABC, START, step


def orbit(transitions, outputs):
    """Return output sets through one full state-set cycle, and tail start."""
    layer = frozenset([0])
    seen, rows = {}, []
    while layer not in seen:
        seen[layer] = len(rows)
        rows.append(frozenset(outputs[i] for i in layer))
        layer = frozenset(j for i in layer for j in transitions[i])
    return rows, seen[layer]


def cost(rows, mu, m):
    """Largest residue book. Work is independent of the numeric size of m."""
    if m <= 0:
        raise ValueError("positive modulus required")
    h = gcd(m, len(rows)-mu)
    tail = [set() for _ in range(h)]
    for i in range(mu, len(rows)):
        tail[i % h].update(rows[i])
    prefix = {}
    for i in range(mu):
        prefix.setdefault(i % m, set()).update(rows[i])
    return max([len(t) for t in tail] +
               [len(v | tail[r % h]) for r, v in prefix.items()])


def optimum(rows, mu):
    period = len(rows)-mu
    bound = max(period, ((mu+period-1)//period)*period)
    best = cost(rows, mu, bound)
    width = (best-1).bit_length()
    first = next(m for m in range(1, bound+1) if cost(rows, mu, m) <= 2**width)
    return best, first


def policy(tau):
    """Reachable (r,a) quotient, then Moore refinement, for fixed gate weights."""
    states = [START[1:3]]
    ids = {states[0]: 0}
    table = []
    for pair in states:
        row = []
        for x in ABC:
            target = None
            if pair is not None:
                _, r, a, p = step((0, *pair, float('-inf')), x)
                if p < tau:
                    target = (r, a)
            if target not in ids:
                ids[target] = len(states)
                states.append(target)
            row.append(ids[target])
        table.append(row)
    labels = [int(q is None) for q in states]
    while True:
        groups = {}
        new = []
        for i, row in enumerate(table):
            key = labels[i], tuple(labels[j] for j in row)
            new.append(groups.setdefault(key, len(groups)))
        if new == labels:
            break
        labels = new
    return [tuple(labels[j] for j in table[labels.index(i)]) for i in range(len(groups))], labels[ids[None]]


def machine(dfa, inputs):
    images = [tuple(inputs)]
    ids = {images[0]: 0}
    transitions, outputs = [], []
    for image in images:
        outputs.append(tuple(dfa[i][ABC.index('S')] for i in image))
        row = []
        for x in 'NRA':
            nxt = tuple(dfa[i][ABC.index(x)] for i in image)
            if nxt not in ids:
                ids[nxt] = len(images)
                images.append(nxt)
            row.append(ids[nxt])
        transitions.append(row)
    return transitions, outputs


def compare(dfa, dead, inputs):
    _, outputs = machine(dfa, inputs)
    return len({tuple(q == dead for q in f) for f in outputs}), len(set(outputs))


def boundaries(dfa, dead):
    return sorted(({0} | {row[ABC.index('S')] for row in dfa}) - {dead})


def sweep():
    for tau in range(6, 14):
        dfa, dead = policy(tau)
        b = boundaries(dfa, dead)
        rows, mu = orbit(*machine(dfa, b))
        yield (tau, len(dfa), len(b), mu, len(rows)-mu, cost(rows, mu, 1),
               cost(rows, mu, 2), max(map(len, rows)), *optimum(rows, mu))


if __name__ == '__main__':
    dfa, dead = policy(9)
    for inputs in (range(len(dfa)), boundaries(dfa, dead)):
        print('inputs, verdict, post-S', len(inputs), *compare(dfa, dead, inputs))
    print('tau states boundaries mu period none parity exact best_mod_count first_best_bits_m')
    for row in sweep():
        print(*row)
