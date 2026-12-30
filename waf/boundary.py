"""Compile exact post-S transformations restricted to session boundaries."""
from gate import ABC
from summary import BLOCK, DFA, state

S = ABC.index("S")
B = sorted(({0} | {row[S] for row in DFA}) - {BLOCK})


def compile_tables():
    # Images of all potential boundary inputs under the current gap.
    images = [bytes(B)]
    ids = {images[0]: 0}
    transitions, outputs, codebook = [], [], {}
    for image in images:
        after = bytes(DFA[q][S] for q in image)
        outputs.append(codebook.setdefault(after, len(codebook)))
        row = []
        for x in "NRA":
            nxt = bytes(DFA[q][ABC.index(x)] for q in image)
            if nxt not in ids:
                ids[nxt] = len(images)
                images.append(nxt)
            row.append(ids[nxt])
        transitions.append(row)
    return transitions, outputs, list(codebook)


NEXT, OUTPUT, BOOK = compile_tables()


def advance(i, x):
    return NEXT[i]["NRA".index(x)]


def decode(q, data):
    if len(data) != 1 or data[0] >= len(BOOK):
        raise ValueError("invalid boundary message")
    return BOOK[data[0]][B.index(q)]


def raw(gap):
    buf = bytearray((len(gap) + 3) // 4)
    for j, x in enumerate(gap):
        buf[j // 4] |= ABC.index(x) << (2 * (j % 4))
    return bytes(buf)


def apply_raw(q, data, n):
    if n < 0 or len(data) != (n + 3) // 4:
        raise ValueError("length")
    for j in range(n):
        x = (data[j // 4] >> (2 * (j % 4))) & 3
        if x == S:
            raise ValueError("unexpected S")
        q = DFA[q][x]
    return DFA[q][S]
