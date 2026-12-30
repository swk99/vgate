import unittest

from continuous import (compile_functions, dense_workload, orbit, pack, replay, security_counts,
                        streaming_size, unpack)
from gate import ABC, TAU, run
from summary import BLOCK, DFA, PRE, classify, encode, state


def representatives(rows, reverse=False):
    words = {0: ''}
    queue = [0]
    for i in queue:
        for x, j in zip(ABC, rows[i]):
            if j not in words:
                words[j] = x + words[i] if reverse else words[i] + x
                queue.append(j)
    return words


class ContinuousTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.functions, cls.append = compile_functions()

    def test_cycles(self):
        for alphabet, expected in [('NRAS', (67, 67, 8, 1)),
                                   ('NRA', (23, 53, 17, 2)),
                                   ('RA', (7, 16, 5, 2))]:
            counts, total, start, period = orbit(alphabet)
            self.assertEqual((counts[8] if len(counts) > 8 else
                              counts[start + (8-start) % period], total, start, period), expected)

    def test_all_predicates_against_scores(self):
        prefixes = representatives(DFA)
        del prefixes[BLOCK]
        gaps = representatives(PRE, reverse=True)
        self.assertEqual((len(prefixes), len(gaps)), (55, 67))
        for i, gap in gaps.items():
            self.assertEqual(encode(gap), i)
            for q, prefix in prefixes.items():
                self.assertEqual(classify(q, i), run(prefix + gap + 'S')[-1] >= TAU)

    def test_transformations(self):
        self.assertEqual(len(self.functions), 23205)
        self.assertEqual(streaming_size(self.functions, self.append), 20970)
        # Verify every function on every start state by direct DFA replay.
        words = representatives(self.append)
        self.assertEqual(len(words), len(self.functions))
        for i, gap in words.items():
            self.assertEqual(self.functions[i], bytes(state(gap, q) for q in range(len(DFA))))

    def test_overlapping_gaps(self):
        events = 'SS' + 'N' * 752 + 'SRASS'
        for lag in (0, 1, 2, 255, 256, 752):
            row = replay(events, lag, self.functions, self.append)
            self.assertEqual((row['decisions'], row['blocks']), (4, 1))
            self.assertEqual(row['max_gap'], lag)
            self.assertEqual(row['errors'] + row['state_errors'], 0)
            self.assertEqual(row['decision_scans'], row['fresh_scans'] + row['repeated_scans'])

    def test_dense_workload_depends_on_prefix(self):
        errors = blind = 0
        for events in dense_workload(0, 100):
            row = replay(events, 2, self.functions, self.append)
            errors += row['errors'] + row['state_errors']
            blind += row['blind_errors']
        self.assertEqual(errors, 0)
        self.assertGreater(blind, 0)

    def test_raw_roundtrip(self):
        for n in (0, 1, 2, 3, 4, 5, 255, 256, 752):
            s = (ABC * 188)[:n]
            self.assertEqual(unpack(pack(s), n), s)

    def test_security_evidence(self):
        self.assertEqual(security_counts(), dict(accept=15000, hold=245800,
                                                 limit=3800, safe=2000))
