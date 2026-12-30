import unittest

from summary import BLOCK, state
from waf.boundary import B, BOOK, NEXT, OUTPUT
from waf.parity import BOOKS, EMIT, LABELS, TABLE, decode, encode, layers


class ParityTests(unittest.TestCase):
    def test_sizes_and_cycle(self):
        rows, start = layers()
        self.assertEqual((start, len(rows)-start), (22, 2))
        self.assertEqual(max(map(len, rows)), 100)
        self.assertEqual([len(x) for x in BOOKS], [99, 101])
        self.assertEqual(set(BOOKS[0]) | set(BOOKS[1]), set(range(135)))
        # Each pair of boundary states can be distinguished at the next S.
        tests = {tuple(f[j] == BLOCK for f in BOOK) for j in range(len(B))}
        self.assertEqual(len(tests), len(B))

    def test_all_product_states_and_transitions(self):
        self.assertEqual(len(TABLE), 1401)
        queue = [(0, 0, "")]
        seen = {(0, 0)}
        for i, p, gap in queue:
            code = encode(gap)
            self.assertLess(code, 128)
            self.assertEqual(EMIT[LABELS[i]], OUTPUT[i])
            for q in B:
                self.assertEqual(decode(q, p, code), state(gap + "S", q))
            for k, j in enumerate(NEXT[i]):
                self.assertEqual(TABLE[LABELS[i]][k], LABELS[j])
                pair = (j, 1-p)
                if pair not in seen:
                    seen.add(pair)
                    queue.append((*pair, gap + "NRA"[k]))
        self.assertEqual(len({i for i, _ in seen}), len(NEXT))

    def test_invalid(self):
        for args in [(0, 0, 99), (0, 1, 101), (0, 2, 0), (0, 0, -1)]:
            with self.assertRaises(ValueError):
                decode(*args)
