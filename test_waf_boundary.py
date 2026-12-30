import unittest
from itertools import product

from gate import run, TAU
from summary import BLOCK, DFA, state
from waf.boundary import B, BOOK, NEXT, OUTPUT, decode
from waf.lab import Session


class BoundaryTests(unittest.TestCase):
    def test_closure(self):
        self.assertEqual((len(B), len(NEXT), len(set(BOOK))), (8, 1515, 135))
        words = {0: ""}
        queue = [0]
        for i in queue:
            for x, j in zip("NRA", NEXT[i]):
                if j not in words:
                    words[j] = words[i] + x
                    queue.append(j)
        self.assertEqual(len(words), len(NEXT))
        for i, g in words.items():
            for q in B:
                self.assertEqual(decode(q, bytes([OUTPUT[i]])), state(g+"S", q))
                for x, j in zip("NRA", NEXT[i]):
                    self.assertEqual(state(g+x, q), state(words[j], q))

    def test_sequences(self):
        for xs in product("NRAS", repeat=6):
            for mode in ("raw", "boundary", "local"):
                session = Session(mode)
                for i, x in enumerate(xs):
                    expected = 409 if x == "S" and run(xs[:i+1])[-1] >= TAU else 204
                    self.assertEqual(session.event(x)[0], expected)
                    if expected == 409:
                        self.assertEqual(session.event("N")[0], 409)
                        break

    def test_invalid(self):
        for data in (b"", bytes([135]), bytes([255]), b"12"):
            with self.assertRaises(ValueError):
                decode(0, data)
