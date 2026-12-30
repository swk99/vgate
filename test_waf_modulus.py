import random
import unittest

from waf.modulus import boundaries, compare, cost, optimum, orbit, policy, sweep


def direct(table, outputs, m):
    queue = [(0, 0)]
    seen = set(queue)
    books = [set() for _ in range(m)]
    for i, r in queue:
        books[r].add(outputs[i])
        for j in table[i]:
            pair = j, (r+1) % m
            if pair not in seen:
                seen.add(pair)
                queue.append(pair)
    return max(map(len, books))


class ModulusTests(unittest.TestCase):
    def test_matched(self):
        dfa, dead = policy(9)
        self.assertEqual(compare(dfa, dead, range(len(dfa))), (53, 818))
        self.assertEqual(compare(dfa, dead, boundaries(dfa, dead)), (9, 135))

    def test_product_crosscheck(self):
        rng = random.Random(31)
        for n in range(1, 11):
            for _ in range(20):
                t = [(rng.randrange(n), rng.randrange(n)) for _ in range(n)]
                out = [rng.randrange(5) for _ in range(n)]
                rows, mu = orbit(t, out)
                values = [direct(t, out, m) for m in range(1, 2*len(rows)+3)]
                self.assertEqual(values, [cost(rows, mu, m) for m in range(1, len(values)+1)])
                widths = [(x-1).bit_length() for x in values]
                self.assertEqual(optimum(rows, mu), (min(values), widths.index(min(widths))+1))

    def test_transient(self):
        # Exact length determines the output. Every residue also sees the tail.
        rows, mu = orbit([[1], [1]], ['initial', 'later'])
        self.assertEqual(max(map(len, rows)), 1)
        self.assertEqual(cost(rows, mu, 10**12), 2)
        self.assertEqual(optimum(rows, mu), (2, 1))

    def test_thresholds(self):
        self.assertEqual([row[0] for row in sweep() if row[-1] == 2], [9, 11, 12])
