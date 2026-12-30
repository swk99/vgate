"""Deterministic local experiments. Run python continuous.py from the repo root."""
import csv
import random
from collections import Counter
from pathlib import Path

from gate import ABC, START, TAU, step
from summary import BLOCK, DFA, MASKS, PRE, classify, encode, state


def orbit(alphabet):
    """Detect cycles of sets, not just equal cardinalities."""
    current = frozenset([0])
    seen, union, counts = {}, set(), []
    while current not in seen:
        seen[current] = len(counts)
        counts.append(len(current))
        union.update(current)
        current = frozenset(PRE[i][ABC.index(x)] for i in current for x in alphabet)
    start = seen[current]
    return counts, len(union), start, len(counts) - start


def compile_functions():
    # BFS numbering. Appending x maps f to delta_x composed with f.
    functions = [bytes(range(len(DFA)))]
    ids = {functions[0]: 0}
    append = []
    for f in functions:
        row = []
        for x in range(len(ABC)):
            g = bytes(DFA[q][x] for q in f)
            if g not in ids:
                ids[g] = len(functions)
                functions.append(g)
            row.append(ids[g])
        append.append(row)
    return functions, append


def streaming_size(functions, append):
    def labels(keys):
        groups = {}
        return [groups.setdefault(key, len(groups)) for key in keys]

    output = [bytes(DFA[q][ABC.index('S')] == BLOCK for q in f) for f in functions]
    ids = labels(output)
    while True:
        new = labels((ids[i], *(ids[j] for j in row)) for i, row in enumerate(append))
        if new == ids:
            return len(set(ids))
        ids = new


def pack(events):
    data = bytearray((len(events) + 3) // 4)
    for i, x in enumerate(events):
        data[i // 4] |= ABC.index(x) << (2 * (i % 4))
    return data


def unpack(data, length):
    return ''.join(ABC[(data[i // 4] >> (2 * (i % 4))) & 3] for i in range(length))


def workload(seed, sessions):
    rng = random.Random(seed)
    for _ in range(sessions):
        # Mix short and long intervals. End most sessions with a forced block.
        end = rng.randint(3, 12)
        events = []
        for i in range(end):
            n = rng.choice([0, 2, 8, 32, 64, 256])
            events.extend(rng.choices('NRA', weights=[96, 3, 1], k=n))
            if i == end - 1 and rng.random() < .8:
                events.extend('RA')
            events.append('S')
        yield ''.join(events)


def dense_workload(seed, sessions):
    """Short gaps, more R and A, no forced RA, so verdicts can depend on the prefix."""
    rng = random.Random(seed)
    for _ in range(sessions):
        events = []
        for _ in range(rng.randint(3, 12)):
            n = rng.choice([0, 2, 4, 8, 16])
            events.extend(rng.choices('NRA', weights=[50, 35, 15], k=n))
            events.append('S')
        yield ''.join(events)


def replay(events, lag, functions, append):
    """In-order delivery with a fixed lag in events. The oracle sees every event."""
    oracle = START
    committed = raw = trans = 0
    base = checkpoint = 0
    out = Counter()
    for i, x in enumerate(events):
        # Log positions [0, i-lag) have arrived before event i.
        delivered = max(0, i - lag)
        while base < delivered:
            committed = state(events[base], committed)
            base += 1
        if x == 'S':
            gap = events[base:i]
            # Raw and transformation receivers can advance after each S.
            # Late log entries already covered by their checkpoint are ignored.
            while checkpoint < delivered:
                raw = state(events[checkpoint], raw)
                trans = state(events[checkpoint], trans)
                checkpoint += 1
            fresh = events[checkpoint:i]
            token = bytes([encode(gap)])
            verdict = classify(committed, token[0])
            # Negative control: assume a fresh session instead of the delivered prefix.
            blind = classify(0, token[0])
            out['empty_prefix'] += delivered == 0
            data = pack(fresh)
            raw = state(unpack(data, len(fresh)) + 'S', raw)
            fid = 0
            for symbol in fresh:
                fid = append[fid][ABC.index(symbol)]
            payload = fid.to_bytes(2, 'big')
            trans = state('S', functions[int.from_bytes(payload, 'big')][trans])
            checkpoint = i + 1
            out.update(decisions=1, decision_bytes=len(token), raw_bytes=len(data),
                       function_bytes=len(payload), decision_scans=len(gap),
                       fresh_scans=len(fresh), repeated_scans=len(gap)-len(fresh))
            out['max_gap'] = max(out['max_gap'], len(gap))
        oracle = step(oracle, x)
        if x == 'S':
            blocked = oracle[-1] >= TAU
            out['blocks'] += blocked
            out['errors'] += int((verdict, raw == BLOCK, trans == BLOCK) != (blocked,) * 3)
            out['state_errors'] += int(raw != trans)
            out['blind_errors'] += int(blind != blocked)
            if blocked:
                break
    return out


def campaign(functions, append, seeds=10, sessions=100, generate=workload,
             lags=(0, 2, 8, 64, 256, 752)):
    for lag in lags:
        for seed in range(seeds):
            total = Counter()
            for events in generate(seed, sessions):
                row = replay(events, lag, functions, append)
                total['max_gap'] = max(total['max_gap'], row.pop('max_gap'))
                total.update(row)
            if total['errors'] or total['state_errors']:
                raise RuntimeError((lag, seed, total))
            yield dict(lag=lag, seed=seed, sessions=sessions, **total)


def security_counts():
    totals = Counter()
    with Path('evidence/security.csv').open(newline='') as source:
        for row in csv.DictReader(source):
            totals[row['expected']] += int(row['requests'])
    return dict(sorted(totals.items()))


def write(path, rows):
    rows = list(rows)
    with open(path, 'w', newline='') as target:
        writer = csv.DictWriter(target, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


if __name__ == '__main__':
    for alphabet in (ABC, 'NRA', 'RA'):
        print(alphabet, orbit(alphabet))
    functions, append = compile_functions()
    print('Functions and streaming states', len(functions), streaming_size(functions, append))
    print('Security requests by expected outcome', security_counts())
    write('continuous.csv', campaign(functions, append))
    write('continuous_dense.csv', campaign(functions, append, generate=dense_workload,
                                           lags=(0, 2, 4, 8, 16, 64)))
