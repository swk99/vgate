"""Attack and failure tests over real HTTP checkers and a real Redis server.

    python security.py --store 127.0.0.1:6379 --out runs/security.csv

Starts three checker processes per configuration behind a small TCP relay, so a
Redis outage can be produced without touching the server. HOLD means status 503.
Expectations: hold, no request may pass. accept, every request must pass.
safe, a request may pass or HOLD but a wrong decision may not be returned.
limit, a documented gap that is expected to pass.
"""
import argparse, asyncio, csv, os, random, socket, subprocess, sys
from collections import namedtuple
from pathlib import Path
from secrets import randbits, token_hex
os.environ.setdefault('VGATE_KEY',token_hex(32))
import aiohttp
import service
from service import HEADER, MODES, POLICY, REVOKE, RESULT, key, make, sign, state
from replay import provision, rotate, sid_key
from experiment import replace_session, workload
from storage import Store

Row=namedtuple('Row','sid v q gap ref')
V=1

class Relay:
    """Forwards to Redis until cut."""
    def __init__(self,addr):
        self.host,port=addr.rsplit(':',1)
        self.port=int(port)
        self.writers=set()
        self.up=True

    async def start(self):
        self.server=await asyncio.start_server(self.serve,'127.0.0.1',0)
        return '127.0.0.1:%d'%self.server.sockets[0].getsockname()[1]

    async def serve(self,r,w):
        if not self.up:
            w.close()
            return
        r2,w2=await asyncio.open_connection(self.host,self.port)
        self.writers|={w,w2}
        async def copy(a,b):
            try:
                while data:=await a.read(65536):
                    b.write(data)
                    await b.drain()
            except OSError:
                pass
            finally:
                b.close()
        await asyncio.gather(copy(r,w2),copy(r2,w))
        self.writers-={w,w2}

    def cut(self):
        self.up=False
        for w in list(self.writers):
            w.close()

class Lab:
    def __init__(self,client,store,relay,urls,procs,backend,window,n,rng):
        self.client,self.store,self.relay=client,store,relay
        self.urls,self.procs=urls,procs
        self.backend,self.window,self.n,self.rng=backend,window,n,rng

    async def sessions(self,n=None):
        rows=[Row(*r) for r in workload(n or self.n,self.rng.randrange(2**31),self.rng.choice((2,8,64)),'synthetic')]
        for row in rows:
            await self.register(row)
        return rows

    async def register(self,row):
        await provision(self.store,row.sid,V,len(row.gap),row.q,self.window)
        await self.store.put(key(row.sid,V,b'g'),row.gap.encode())
        await self.store.put(key(row.sid,V,b's'),bytes([state(row.gap,row.q)]))

    async def send(self,packet,sid,ref=None,shift=0,path='/check'):
        """Returns (accepted, wrong)."""
        url=self.urls[(sid+shift)%len(self.urls)]+path
        async with self.client.post(url,data=packet) as res:
            data=await res.read()
            if res.status!=200:
                if (res.status,data)!=(503,b'HOLD') and res.status!=413:
                    raise RuntimeError(f'unexpected reply {res.status}')
                return 0,0
            return 1,int(ref is not None and RESULT.unpack(data)[0]!=ref)

    async def many(self,jobs):
        gate=asyncio.Semaphore(32)
        async def one(job):
            async with gate:
                return await self.send(*job)
        got=await asyncio.gather(*(one(j) for j in jobs))
        return len(got),sum(a for a,_ in got),sum(w for _,w in got)

def packet(mode,row,seq,**change):
    f=dict(policy=POLICY,sid=row.sid,v=V,d=len(row.gap))|change
    payload=make(mode,row.sid,V,seq,row.gap)[HEADER.size:-16]
    return sign(HEADER.pack(f['policy'],f['sid'],f['v'],seq,f['d'],MODES.index(mode)),payload)

async def used(lab,mode,seq=5):
    """Sessions whose number seq has been accepted once."""
    rows=await lab.sessions()
    jobs=[(packet(mode,r,seq),r.sid,r.ref) for r in rows]
    n,ok,wrong=await lab.many(jobs)
    if (ok,wrong)!=(n,0):
        raise RuntimeError(f'valid traffic failed: {mode} {ok}/{n}, {wrong} wrong')
    return rows,jobs

async def valid(lab,mode):
    rows=await lab.sessions()
    total=[0,0,0]
    for seq in (1,2,9):
        got=await lab.many([(packet(mode,r,seq),r.sid,r.ref) for r in rows])
        total=[a+b for a,b in zip(total,got)]
    return total

async def reordered(lab,mode):
    rows,_=await used(lab,mode,9)
    return await lab.many([(packet(mode,r,s),r.sid,r.ref) for r in rows for s in (7,8)])

async def replay(lab,mode):
    _,jobs=await used(lab,mode)
    return await lab.many(jobs*3)

async def replay_race(lab,mode):
    # Counts passes beyond the first for 20 simultaneous copies.
    rows=await lab.sessions()
    copies=20
    extra=wrong=0
    for r in rows:
        p=packet(mode,r,5)
        got=await asyncio.gather(*(lab.send(p,r.sid,r.ref,i if lab.backend=='redis' else 0) for i in range(copies)))
        passed=sum(a for a,_ in got)
        if passed<1:
            raise RuntimeError('no copy passed')
        extra+=passed-1
        wrong+=sum(w for _,w in got)
    return len(rows)*(copies-1),extra,wrong

async def replay_elsewhere(lab,mode):
    _,jobs=await used(lab,mode)
    return await lab.many([(p,sid,ref,shift) for p,sid,ref in jobs for shift in (1,2)])

async def old_number(lab,mode):
    rows,_=await used(lab,mode,50)
    return await lab.many([(packet(mode,r,s),r.sid,r.ref) for r in rows for s in (1,10,18)])

async def bit_flip(lab,mode):
    rows=await lab.sessions()
    jobs=[]
    for r in rows:
        p=packet(mode,r,5)
        for i in range(len(p)):
            jobs.append((p[:i]+bytes([p[i]^(1<<lab.rng.randrange(8))])+p[i+1:],r.sid))
    return await lab.many(jobs)

async def resized(lab,mode):
    rows=await lab.sessions()
    jobs=[]
    for r in rows:
        p=packet(mode,r,5)
        jobs+=[(p[:lab.rng.randrange(len(p))],r.sid),(p+b'\0',r.sid),(p[:HEADER.size]+b'\0'+p[HEADER.size:],r.sid)]
    return await lab.many(jobs)

async def wrong_key(lab,mode):
    rows=await lab.sessions()
    kept,service.SECRET=service.SECRET,os.urandom(32)
    try:
        jobs=[(packet(mode,r,5),r.sid) for r in rows]
    finally:
        service.SECRET=kept
    return await lab.many(jobs)

async def splice(lab,mode):
    # Header of one session with the payload and tag of another.
    rows=await lab.sessions()
    jobs=[]
    for a,b in zip(rows,rows[1:]+rows[:1]):
        jobs.append((packet(mode,a,5)[:HEADER.size]+packet(mode,b,5)[HEADER.size:],a.sid))
    return await lab.many(jobs)

async def mode_swap(lab,mode):
    rows=await lab.sessions()
    jobs=[]
    for r in rows:
        p=packet(mode,r,5)
        jobs+=[(p[:HEADER.size-1]+bytes([m])+p[HEADER.size:],r.sid) for m in range(len(MODES)+1) if m!=MODES.index(mode)]
    return await lab.many(jobs)

def signed(**change):
    async def case(lab,mode):
        rows=await lab.sessions()
        jobs=[]
        for r in rows:
            c={k:f(r) for k,f in change.items()}
            jobs.append((packet(mode,r,5,**c),r.sid))
        return await lab.many(jobs)
    return case

async def unknown_session(lab,mode):
    rows=await lab.sessions()
    return await lab.many([(packet(mode,r._replace(sid=s),5),s) for r in rows for s in [randbits(64)]])

async def rotated(lab,mode,fresh):
    rows,_=await used(lab,mode)
    news=[]
    for r in rows:
        new=r._replace(sid=randbits(64))
        await replace_session(lab.client,','.join(lab.urls),lab.store,lab.backend,r.sid,new.sid,V,len(r.gap),r.q,lab.window)
        await lab.store.put(key(new.sid,V,b'g'),r.gap.encode())
        await lab.store.put(key(new.sid,V,b's'),bytes([state(r.gap,r.q)]))
        news.append(new)
    if fresh:
        return await lab.many([(packet(mode,r,1),r.sid,r.ref) for r in news])
    return await lab.many([(packet(mode,r,s),r.sid,r.ref) for r in rows for s in (4,5,6,10**6)])

async def old_session(lab,mode):
    return await rotated(lab,mode,False)

async def unconfirmed(lab,mode):
    # Redis already marks the old session, but its owner was not told yet.
    rows,_=await used(lab,mode)
    for r in rows:
        await rotate(lab.store,r.sid,randbits(64),V,len(r.gap),r.q,lab.window)
    return await lab.many([(packet(mode,r,s),r.sid,r.ref) for r in rows for s in (6,10**6)])

async def new_session(lab,mode):
    return await rotated(lab,mode,True)

async def forged_revoke(lab,mode):
    # A forged revocation must not stop the real session.
    rows,_=await used(lab,mode)
    n,ok,_=await lab.many([(REVOKE.pack(255,r.sid)+os.urandom(16),r.sid,None,0,'/revoke') for r in rows])
    if ok:
        return n,ok,0
    m,alive,wrong=await lab.many([(packet(mode,r,6),r.sid,r.ref) for r in rows])
    if alive!=m:
        raise RuntimeError('a forged revocation stopped a session')
    return n,ok,wrong

async def lost_admission(lab,mode):
    _,jobs=await used(lab,mode)
    for _,sid,_ in jobs:
        await delete(lab.store,sid_key(sid))
    return await lab.many(jobs)

async def reused_id(lab,mode):
    rows,jobs=await used(lab,mode)
    for r in rows:
        await delete(lab.store,sid_key(r.sid))
        await lab.register(r)
    return await lab.many(jobs)

async def lost_records(lab,mode):
    rows,_=await used(lab,mode)
    for r in rows:
        await delete(lab.store,key(r.sid,V,b'g'))
        await delete(lab.store,key(r.sid,V,b's'))
    return await lab.many([(packet(mode,r,6),r.sid,r.ref) for r in rows])

async def corrupt_records(lab,mode):
    rows,_=await used(lab,mode)
    for r in rows:
        await lab.store.put(key(r.sid,V,b'g'),b'XX')
        await lab.store.put(key(r.sid,V,b's'),b'\xff')
    return await lab.many([(packet(mode,r,6),r.sid,r.ref) for r in rows])

async def delete(store,k):
    # The client has no integer replies, so it raises on ':1'.
    try:
        await store.execute(b'DEL',k)
    except ValueError:
        pass

# name, function, expectation for (backend, mode, window)
def lookup(backend,mode,window):
    if mode in ('log','state','fused'):
        return 'hold'
    return 'safe' if mode in ('none','contains') else 'accept'

CASES=[('valid requests',valid,'accept'),
 ('valid, reordered',reordered,lambda b,m,w:'accept' if w==32 else 'hold'),
 ('replay',replay,'hold'),
 ('replay, 20 at once',replay_race,'hold'),
 ('replay to another checker',replay_elsewhere,'hold'),
 ('old unused number',old_number,'hold'),
 ('one bit changed',bit_flip,'hold'),
 ('cut or extended',resized,'hold'),
 ('wrong key',wrong_key,'hold'),
 ('payload of another session',splice,'hold'),
 ('method byte changed',mode_swap,'hold'),
 ('other policy version, signed',signed(policy=lambda r:POLICY+1),'hold'),
 ('other snapshot version, signed',signed(v=lambda r:V+1),'hold'),
 ('other gap length, signed',signed(d=lambda r:len(r.gap)-1),'hold'),
 ('unknown session, signed',unknown_session,'hold'),
 ('old session after rotation',old_session,'hold'),
 ('old session, owner not told yet',unconfirmed,lambda b,m,w:'hold' if b=='redis' else 'limit'),
 ('new session after rotation',new_session,'accept'),
 ('forged revocation',forged_revoke,'hold'),
 ('replay, admission record lost',lost_admission,'hold'),
 ('log and state records lost',lost_records,lookup),
 ('log and state records corrupt',corrupt_records,lookup),
 ('replay, record lost and ID reused',reused_id,lambda b,m,w:'limit' if b=='redis' else 'hold')]

async def outage(lab,modes):
    """Redis unreachable. Shared admission must HOLD. Owners keep deciding from memory."""
    ready={m:(await used(lab,m))[0] for m in modes}
    lab.relay.cut()
    for m in modes:
        want='hold' if lab.backend=='redis' or m in ('log','state') else 'safe' if m in ('none','contains') else 'accept'
        yield 'new request, Redis down',m,want,await lab.many([(packet(m,r,6),r.sid,r.ref) for r in ready[m]])
        yield 'replay, Redis down',m,'hold',await lab.many([(packet(m,r,5),r.sid,r.ref) for r in ready[m]])

async def launch(client,addr,backend,window):
    env=os.environ|dict(STORE=addr,REPLAY=backend,WINDOW=str(window))
    # service.py always listens on port 8080, so run its app on a free port.
    code=('import os,sys,asyncio;from aiohttp import web;from service import app;'
          'web.run_app(app(os.environ["STORE"],os.environ["REPLAY"],1000,int(os.environ["WINDOW"])),'
          'host="127.0.0.1",port=int(sys.argv[1]),access_log=None,print=None)')
    procs,urls=[],[]
    for _ in range(3):
        with socket.socket() as s:
            s.bind(('127.0.0.1',0))
            port=s.getsockname()[1]
        procs.append(subprocess.Popen([sys.executable,'-c',code,str(port)],env=env,cwd=Path(__file__).parent))
        urls.append(f'http://127.0.0.1:{port}')
    for url in urls:
        for _ in range(100):
            try:
                async with client.get(url+'/health'):
                    break
            except aiohttp.ClientError:
                await asyncio.sleep(.1)
    return procs,urls

def stop(procs):
    for p in procs:
        p.kill()
        p.wait()

async def configuration(args,store,backend,window,write):
    rng=random.Random(args.seed)
    modes=[m for m in MODES if backend=='redis' or m!='fused']
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as client:
        relay=Relay(args.store)
        addr=await relay.start()
        procs,urls=await launch(client,addr,backend,window)
        lab=Lab(client,store,relay,urls,procs,backend,window,args.n,rng)
        try:
            for name,case,want in CASES:
                for mode in modes:
                    expect=want if isinstance(want,str) else want(backend,mode,window)
                    write(name,mode,expect,await case(lab,mode))
            if backend=='local':
                # The owner restarts with empty memory. It must not start over.
                before={m:await used(lab,m) for m in modes}
                stop(procs)
                procs,lab.urls=await launch(client,addr,backend,window)
                for m,(rows,jobs) in before.items():
                    write('replay, owner restarted',m,'hold',await lab.many(jobs))
                    write('new request, owner restarted',m,'hold',await lab.many([(packet(m,r,6),r.sid,r.ref) for r in rows]))
            async for name,mode,expect,got in outage(lab,modes):
                write(name,mode,expect,got)
        finally:
            stop(procs)
            relay.server.close()

async def main(args):
    store=Store(args.store)
    failed=total=0
    Path(args.out).parent.mkdir(parents=True,exist_ok=True)
    with open(args.out,'x',newline='') as f:
        out=csv.writer(f,lineterminator='\n')
        out.writerow('case replay window mode expected requests passed wrong ok'.split())
        for backend in ('redis','local'):
            for window in (1,32):
                def write(name,mode,expect,got):
                    nonlocal failed,total
                    n,passed,wrong=got
                    ok=wrong==0 and {'hold':passed==0,'accept':passed==n,'safe':True,'limit':passed==n}[expect]
                    out.writerow([name,backend,window,mode,expect,n,passed,wrong,int(ok)])
                    f.flush()
                    total+=n
                    failed+=not ok
                    if not ok:
                        print('UNEXPECTED',name,backend,window,mode,expect,got)
                await configuration(args,store,backend,window,write)
                print(backend,'window',window,'done')
    store.close()
    print(total,'requests,',failed,'unexpected results')
    if failed:
        raise SystemExit(1)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--store',required=True,help='disposable Redis, host:port')
    p.add_argument('--n',type=int,default=100,help='sessions per case')
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--out',default='runs/security.csv')
    asyncio.run(main(p.parse_args()))
