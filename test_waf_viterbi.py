import random
import unittest
from itertools import product
from math import inf

from gate import ABC, START, TAU, run, step
from waf.viterbi import apply, compact, gap, matrix, successor, transfer, witness


class ViterbiTests(unittest.TestCase):
    def test_paths(self):
        for n in range(6):
            for word in product(ABC, repeat=n):
                paths = [(0, 0)]
                for x in word:
                    paths = [(j, s + row[i]) for i, s in paths
                             for j, row in enumerate(matrix(x)) if row[i] != -inf]
                scores = tuple(max((s for j, s in paths if j == i), default=-inf)
                               for i in range(4))
                self.assertEqual(scores, run(word))
                self.assertEqual(apply(transfer(word), START), scores)

    def test_clipped(self):
        states = [START]
        seen = set(states)
        for v in states:
            for x in ABC:
                u = step(v, x)
                if u[-1] < TAU and u not in seen:
                    states.append(u)
                    seen.add(u)
        self.assertEqual(len(states), 934)
        rng = random.Random(11)
        for i in range(3000):
            v = states[i % len(states)]
            word = ''.join(rng.choices(ABC, k=i % 33))
            m = transfer(word)
            exact = run(word, v)
            self.assertEqual(apply(m, v), exact)
            c = compact(m, [(0, 0), (-3, 15), (-4, 17)], TAU)
            self.assertEqual(successor(c, v, TAU), None if exact[-1] >= TAU else exact[:-1])

    def test_sparse_family(self):
        for k in (1, 2, 3):
            vectors = set()
            for bits in product(range(2), repeat=k*k):
                rows = [bits[i:i+k] for i in range(0, k*k, k)]
                g = gap(rows)
                outcomes = []
                for i in range(k):
                    pre = ['seed'] + ['shift']*(k-1-i) + ['S']
                    result = witness(k, pre + g + ['S'])
                    self.assertEqual(result[2*k:3*k], rows[i])
                    self.assertLess(result[-1], 1)
                    for j in range(k):
                        post = ['move']*(k-1-j) + ['read', 'S']
                        outcomes.append(witness(k, pre + g + ['S'] + post)[-1])
                self.assertEqual(tuple(outcomes), bits)
                vectors.add(tuple(outcomes))
            self.assertEqual(len(vectors), 2**(k*k))

    def test_four_levels(self):
        for digits in product(range(4), repeat=4):
            g = gap([digits[:2], digits[2:]])
            for i, j in product(range(2), repeat=2):
                for cut in range(1, 4):
                    seq = (['seed'] + ['shift']*(1-i) + ['S'] + g + ['S']
                           + ['move']*(1-j) + [('test', 3-cut), 'S'])
                    self.assertEqual(witness(2, seq)[-1] >= 3, digits[2*i+j] >= cut)
