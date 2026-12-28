import asyncio
import unittest
import os
import secrets
from secrets import randbits
from unittest.mock import patch
from aiohttp.test_utils import TestClient, TestServer
from service import app, make, HEADER, sign, header, RESULT, revocation
from storage import fixture, Store, NoScript
from replay import provision, rotate, Admission, CLAIM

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

    async def client(self,kind='redis',timeout=1000,window=1):
        client=TestClient(TestServer(app(self.addr,kind,timeout,window)))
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

    async def test_fused_reads_once(self):
        from service import key
        from summary import state
        c=await self.client()
        packet=make('fused',self.sid,5,1,'RA')
        self.assertIsNone(await self.send(c,packet))
        await self.store.put(key(self.sid,5,b's'),bytes([state('RA')]))
        vote,hold,rpc,_,guard,_,_=await self.send(c,packet)
        self.assertEqual((vote,hold,rpc,guard),(1,0,0,1))
        self.assertIsNone(await self.send(c,packet))
        regular=await self.send(c,make('state',self.sid,5,2,'RA'))
        self.assertEqual((regular[0],regular[2]+regular[4]),(vote,2))

    async def test_window(self):
        for kind in ('local','redis'):
            self.sid=randbits(64)
            await provision(self.store,self.sid,5,2,0,32)
            c=await self.client(kind,window=32)
            for high in (256,65536,2**53+1,2**64-1):
                self.assertIsNotNone(await self.send(c,self.packet(high)))
                self.assertIsNone(await self.send(c,self.packet(high-32)))
                self.assertIsNotNone(await self.send(c,self.packet(high-31)))
                self.assertIsNone(await self.send(c,self.packet(high-31)))
                out=await asyncio.gather(*(self.send(c,self.packet(high-1)) for _ in range(8)))
                self.assertEqual(out.count(None),7)

    async def test_three_direct_owners(self):
        from experiment import target_url
        clients=[await self.client('local') for _ in range(3)]
        base=randbits(60)
        for sid in range(3):
            await provision(self.store,sid+base,5,2,0)
            route=int(target_url('0,1,2',sid+base)[0])
            packet=lambda n: make('summary',sid+base,5,n,'RA')
            self.assertEqual((await self.send(clients[route],packet(1)))[4],1)
            self.assertIsNone(await self.send(clients[(route+1)%3],packet(2)))
            self.assertEqual((await self.send(clients[route],packet(2)))[4],0)

    async def test_replace_session_revokes_unused_numbers(self):
        from experiment import replace_session
        for kind in ('redis','local'):
            for window in (1,32):
                old,new=randbits(64),randbits(64)
                await provision(self.store,old,5,2,0,window)
                c=await self.client(kind,window=window)
                url=str(c.make_url('')).rstrip('/')
                packet=lambda sid,n: make('summary',sid,5,n,'RA')
                self.assertIsNotNone(await self.send(c,packet(old,40)))
                await replace_session(c.session,url,self.store,kind,old,new,5,2,0,window)
                for n in (38,40,41):
                    self.assertIsNone(await self.send(c,packet(old,n)))
                self.assertIsNotNone(await self.send(c,packet(new,1)))
                with self.assertRaises(ValueError):
                    await provision(self.store,old,5,2,0,window)

    async def test_local_revocation_needs_the_owner(self):
        from experiment import replace_session
        owner,other=[await self.client('local') for _ in range(2)]
        self.assertIsNotNone(await self.send(owner,self.packet(1)))
        wrong=str(other.make_url('')).rstrip('/')
        with self.assertRaises(RuntimeError):
            await replace_session(owner.session,wrong,self.store,'local',self.sid,randbits(64),5,2,0)
        # Redis is marked, but the owner decides from memory until it is told.
        self.assertIsNotNone(await self.send(owner,self.packet(2)))
        right=str(owner.make_url('')).rstrip('/')
        await replace_session(owner.session,right,self.store,'local',self.sid,randbits(64),5,2,0)
        self.assertIsNone(await self.send(owner,self.packet(3)))

    async def test_revoke_before_first_claim(self):
        from experiment import replace_session
        c=await self.client('local')
        url=str(c.make_url('')).rstrip('/')
        await replace_session(c.session,url,self.store,'local',self.sid,randbits(64),5,2,0)
        self.assertIsNone(await self.send(c,self.packet(1)))

    async def test_rotate_onto_existing_id_changes_nothing(self):
        taken=randbits(64)
        await provision(self.store,taken,5,2,0)
        with self.assertRaises(ValueError):
            await rotate(self.store,self.sid,taken,5,2,0)
        self.assertIsNotNone(await self.send(await self.client(),self.packet(1)))

    async def test_revoke_rejects_other_messages(self):
        c=await self.client('local')
        self.assertIsNotNone(await self.send(c,self.packet(1)))
        good=revocation(self.sid)
        for bad in (b'',good[:-1]+bytes([good[-1]^1]),good+b'x',self.packet(2)):
            async with c.post('/revoke',data=bad) as r:
                self.assertEqual((r.status,await r.read()),(503,b'HOLD'))
        self.assertIsNone(await self.send(c,good))
        self.assertIsNotNone(await self.send(c,self.packet(2)))

    async def test_script_cache_miss_falls_back_once(self):
        # A real Redis may already hold the script, so change its digest there.
        body=CLAIM+(b'\n-- '+secrets.token_hex(8).encode() if os.getenv('TEST_REDIS') else b'')
        run=lambda n: Admission(self.store).remote(self.sid,5,2,n,0)
        with patch('replay.CLAIM',body):
            first=await run(1)
            second=await run(2)
        self.assertEqual((first[1],second[1]),(2,1))
        self.assertLess(second[2],300)
        with self.assertRaises(NoScript):
            await self.store.execute(b'EVALSHA',b'0'*40,b'0')
