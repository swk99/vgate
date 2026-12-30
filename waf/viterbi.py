"""Exact integer max-plus summaries. Rows are destinations, columns sources."""
from math import inf

NEG = -inf


def matrix(x):
    if x not in tuple("NRAS"):
        raise ValueError(x)
    return ((0, NEG, NEG, NEG),
            (3 if x == "R" else -3, 1 if x == "R" else -1, NEG, NEG),
            (2 if x == "A" else -4, 3 if x == "A" else -2,
             1 if x == "A" else -1, NEG),
            (NEG, NEG, 4 if x == "S" else -3, 0))


def apply(m, v):
    return tuple(max(a+b for a, b in zip(row, v, strict=True)) for row in m)


def product(left, right):
    return tuple(zip(*(apply(left, col) for col in zip(*right))))


def transfer(word):
    m = tuple(tuple(0 if i == j else NEG for j in range(4)) for i in range(4))
    for x in word:
        m = product(matrix(x), m)
    return m


def compact(m, intervals, tau):
    """Clipped coefficients, omitting peak input. None means never finite.
    Returns conceptual entries, not a bit-packed serialization.
    """
    rows = []
    for i, row in enumerate(m):
        dest = intervals[i] if i < len(intervals) else (tau, tau)
        codes = []
        for w, src in zip(row[:-1], intervals, strict=True):
            if src is None or dest is None or w < dest[0]-src[1]:
                codes.append(NEG)
            else:
                codes.append(min(w, dest[1]-src[0]))
        rows.append(tuple(codes))
    return tuple(rows)


def successor(codes, prefix, tau):
    values = apply(codes, prefix[:-1])
    return None if values[-1] >= tau else values[:-1]


def witness(k, word):
    """Sparse ordered max-plus family. Digits are nonnegative integers."""
    x = [NEG] * k
    w = [NEG] * k
    o = [NEG] * k
    probe = peak = NEG
    for op in word:
        if op == 'seed':
            x[0] = 0
        elif op == 'shift':
            x = [NEG] + x[:-1]
        elif isinstance(op, int):
            w = [x[-1] + op] + w[:-1]
        elif op == 'commit':
            o = [max(a, b) for a, b in zip(o, w)]
        elif op == 'move':
            o = [NEG] + o[:-1]
        elif isinstance(op, tuple) and op[0] == 'test':
            probe = o[-1] + op[1]
        elif op == 'read':
            probe = o[-1]
        elif op == 'S':
            peak = max(peak, probe)
        else:
            raise ValueError(op)
    return tuple(x+w+o+[probe, peak])


def gap(rows):
    return [op for row in rows for op in (*reversed(row), 'commit', 'shift')]
