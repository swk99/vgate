import asyncio
import unittest
import os
from secrets import randbits
from aiohttp.test_utils import TestClient, TestServer
from service import app, make, HEADER, sign, header, RESULT
from storage import fixture, Store
from replay import provision

class AdmissionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.addr=os.getenv('TEST_REDIS')
        if not self.addr:
            self.server,self.addr=await fixture()
            self.addAsyncCleanup(self.server.wait_closed)
            self.addCleanup(self.server.close)
        self.store=Store(self.addr)
        self.addCleanup(self.store.close)
        self.sid=randbits(64)
        await provision(self.store,self.sid,5,2,0)

    async def client(self,kind='redis',timeout=1000):
        client=TestClient(TestServer(app(self.addr,kind,timeout)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    def packet(self,n=1):
        return make('summary',self.sid,5,n,'RA')

    async def send(self,c,p,delay=0):
        async with c.post('/check',data=p,headers={
            'X-Expected':p[:HEADER.size].hex(),'X-Delay':str(delay)}) as r:
            data=await r.read()
            if r.status==503:
                self.assertEqual(data,b'HOLD')
                return None
            self.assertEqual(r.status,200)
            return RESULT.unpack(data)

    async def test_race_across_checkers(self):
        for kind in ('redis','local'):
            if kind=='local':
                self.sid=randbits(64)
                await provision(self.store,self.sid,5,2,0)
            clients=[await self.client(kind) for _ in range(2)]
            out=await asyncio.gather(*(self.send(clients[i%2],self.packet()) for i in range(24)))
            self.assertEqual(out.count(None),23)
            accepted=next(v for v in out if v is not None)
            self.assertEqual(accepted[:4],(1,0,0,0))
            self.assertEqual(accepted[4],1)

    async def test_restart_and_out_of_order(self):
        first=await self.client()
        self.assertIsNotNone(await self.send(first,self.packet(2**53)))
        await first.close()
        second=await self.client()
        for n in (1,2**53):
            self.assertIsNone(await self.send(second,self.packet(n)))
        self.assertIsNotNone(await self.send(second,self.packet(2**53+1)))

    async def test_local_owner_loss(self):
        c=await self.client('local')
        self.assertEqual((await self.send(c,self.packet()))[4],1)
        self.assertEqual((await self.send(c,self.packet(2)))[4],0)
        self.assertIsNone(await self.send(c,self.packet(2)))
        await c.close()
        other=await self.client('local')
        self.assertIsNone(await self.send(other,self.packet(3)))
        self.assertIsNone(await self.send(await self.client(),self.packet(3)))

    async def test_invalid_does_not_consume(self):
        c=await self.client()
        h=header('summary',self.sid,5,1,2)
        self.assertEqual(HEADER.unpack(h),(2,self.sid,5,1,2,5))
        for p in (sign(h,b''),sign(h,b'\xff'),sign(b'\x01'+h[1:],b'\0'),
                  make('summary',self.sid,4,2,'RA'),self.packet(0),
                  make('summary',self.sid,5,1,'N'),self.packet()[:-1],
                  make('summary',self.sid^1,5,1,'RA')):
            self.assertIsNone(await self.send(c,p))
        self.assertIsNotNone(await self.send(c,self.packet()))
        with self.assertRaises(ValueError):
            await provision(self.store,self.sid,5,2,0)

    async def test_deadline(self):
        c=await self.client('redis',20)
        self.assertIsNone(await self.send(c,self.packet(),100))
