import asyncio
from itertools import product
import unittest
from gate import ABC, run, TAU
from summary import N, DFA, MASKS, PRE, BLOCK, encode, state, counts, classify
from service import make, infer, pack, unpack, MODES, evaluate, key
from storage import Store, fixture
from replay import Admission
from experiment import prepare, workload

class Proof(unittest.TestCase):
    def test_closure(self):
        self.assertEqual((N,len(DFA),len(set(MASKS))),(935,56,67))
        self.assertEqual(list(counts())[:9],[1,3,10,18,30,40,50,61,67])
        for i,row in enumerate(PRE):
            for q in range(56):
                for j,k in enumerate(row):
                    self.assertEqual(classify(q,k),classify(DFA[q][j],i))

    def test_exact(self):
        prefixes={0:''}
        for _ in range(56):
            for q,w in list(prefixes.items()):
                for j,t in enumerate(DFA[q]):
                    prefixes.setdefault(t,w+ABC[j])
        self.assertEqual(len(prefixes),56)
        for d in range(1,5):
            for q,p in prefixes.items():
                votes={None:set(),True:set(),False:set()}
                for g in map(''.join,product(ABC,repeat=d)):
                    expected=run(p+g+'S')[-1]>=TAU
                    votes[None].add(expected)
                    votes['A' in g].add(expected)
                    self.assertEqual(unpack(pack(g),d),g)
                    self.assertEqual(classify(q,encode(g)),expected)
                for bit,v in votes.items():
                    self.assertEqual(infer(q,d,bit),next(iter(v)) if len(v)==1 else None)

class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_six(self):
        server,addr=await fixture()
        store=Store(addr)
        try:
            admission=Admission(store)
            for d in (2,8):
                rows=list(workload(20,42,d,'synthetic'))
                await prepare(store,rows)
                for sid,v,q,g,ref in rows:
                    for seq,mode in enumerate(MODES,1):
                        packet=make(mode,sid,v,seq,g)
                        r=await evaluate(packet,admission,0)
                        self.assertEqual(r[0],ref)
                        self.assertEqual(r[2],int(mode in ('log','state') or r[1]))
            with self.assertRaises(ValueError):
                await evaluate(make('log',0,0,1,'RA'),admission,0)
        finally:
            store.close()
            server.close()
            await server.wait_closed()
