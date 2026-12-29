import random, unittest
from public.replay_public import HOLD, DFA, BLOCK, feed, fresh, R, A, S
from service import infer
from gate import run, TAU, ABC

class Public(unittest.TestCase):
    def test_hold_matches_service(self):
        for q in range(len(DFA)):
            if q!=BLOCK:
                for d in (0,1,2,3,8,64):
                    for bit in (None,0,1):
                        # An impossible hint has no decision to make.
                        if bit==1 and d==0:
                            continue
                        b=None if bit is None else bool(bit)
                        self.assertEqual(HOLD[bit][q][d],infer(q,d,b) is None)

    def test_counts_against_score_recursion(self):
        rng=random.Random(1)
        out=fresh()
        blocked=points=allow=0
        for _ in range(400):
            s=[rng.choices(range(4),[5,3,2,2])[0] for _ in range(rng.randint(1,40))]
            feed([(x,float(i),None) for i,x in enumerate(s)],out)
            w=''.join(ABC[x] for x in s)
            blocked+=run(w)[-1]>=TAU
            for i,x in enumerate(w):
                if x=='S':
                    ref=run(w[:i+1])[-1]>=TAU
                    if i>=2:
                        points+=1
                        allow+=ref and run(w[:i-2]+'S')[-1]<TAU
                    if ref:
                        break
        t=out['published']
        self.assertEqual(t['session']['blocked'],blocked)
        self.assertEqual(t['live','d',2]['n'],points)
        self.assertEqual(t['live','d',2]['stale_false_allow'],allow)
        self.assertEqual(sum(t[k]['summary_mismatch'] for k in t if k[0] in ('first','live','all')),0)

    def test_requests_and_idle_split(self):
        out=fresh()
        feed([(R,0,'a'),(A,5,'b'),(S,9,'o'),(S,9,'o'),(R,9000,'c')],out)
        self.assertEqual(out['published']['session']['events'],4)
        self.assertEqual(out['idle30']['session']['sessions'],2)
        # A 5 second delay hides A but not R.
        self.assertEqual(out['published']['live','lag',5]['gap_events'],1)

if __name__=='__main__':
    unittest.main()
