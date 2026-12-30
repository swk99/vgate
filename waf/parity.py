"""Exact post-S state codes with known gap parity. Run python -m waf.parity."""
from waf.boundary import B, BOOK, NEXT, OUTPUT


def layers():
    # Unary orbit of sets of streaming states. Never stop on counts alone.
    current = frozenset([0])
    seen = {}
    rows = []
    while current not in seen:
        seen[current] = len(rows)
        rows.append(frozenset(OUTPUT[i] for i in current))
        current = frozenset(j for i in current for j in NEXT[i])
    return rows, seen[current]


def parity_books():
    # Reachability in the product with a two-state length counter.
    queue = [(0, 0)]
    seen = set(queue)
    books = [set(), set()]
    for i, p in queue:
        books[p].add(OUTPUT[i])
        for j in NEXT[i]:
            pair = (j, 1-p)
            if pair not in seen:
                queue.append(pair)
                seen.add(pair)
    return tuple(tuple(sorted(book)) for book in books)


def minimize():
    # Minimal forward machine emitting the original full vector identifier.
    labels = OUTPUT
    while True:
        groups = {}
        refined = []
        for i, row in enumerate(NEXT):
            key = (labels[i], tuple(labels[j] for j in row))
            refined.append(groups.setdefault(key, len(groups)))
        if refined == labels:
            break
        labels = refined
    reps = [labels.index(i) for i in range(len(groups))]
    table = [tuple(labels[j] for j in NEXT[i]) for i in reps]
    return labels, table, [OUTPUT[i] for i in reps]


BOOKS = parity_books()
INDEX = [{fid: k for k, fid in enumerate(book)} for book in BOOKS]
LABELS, TABLE, EMIT = minimize()


def encode(gap):
    i = 0
    for x in gap:
        i = TABLE[i]["NRA".index(x)]
    return INDEX[len(gap) % 2][EMIT[i]]


def decode(q, parity, code):
    if parity not in (0, 1) or not 0 <= code < len(BOOKS[parity]):
        raise ValueError("invalid parity or code")
    return BOOK[BOOKS[parity][code]][B.index(q)]


if __name__ == "__main__":
    rows, start = layers()
    print("exact-length counts", [len(row) for row in rows])
    print("cycle start and period", start, len(rows)-start)
    print("even and odd", *map(len, BOOKS))
    print("unconditional", len(BOOK), "forward states", len(TABLE))
