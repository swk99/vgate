"""Open-loop HTTP replay with target-time latencies. See README for protocol."""
import argparse, asyncio, csv, math, os, random, struct, time, json
from pathlib import Path
from secrets import randbits
import aiohttp
from aiohttp import web
from service import MODES, app, make, key, state, HEADER, RESULT, revocation
from client import RawClient
from replay import provision, rotate
from itertools import count as counter
from storage import Store, fixture, until
from bench import sessions
from gate import run, TAU

def workload(n,seed,d,dist):
    rng=random.Random(seed)
    for i,(_,s) in enumerate(sessions(n,seed)):
        if dist=='browse':
            seq=''.join(rng.choices('NRAS',weights=[70,20,7,3],k=10+d))
        else:
            seq=s[:-1].rjust(d,'N')
        prefix,g=seq[:-d],seq[-d:]
        yield randbits(64),1,state(prefix),g,run(seq+'S')[-1]>=TAU

def target_url(url,sid):
    hosts=url.split(',')
    return hosts[sid%len(hosts)].rstrip('/')+'/check'

async def prepare(store,rows,window=1):
    async def put(row):
        sid,v,q,g,_=row
        await provision(store,sid,v,len(g),q,window)
        await store.put(key(sid,v,b'g'),g.encode())
        await store.put(key(sid,v,b's'),bytes([state(g,q)]))
    for i in range(0,len(rows),32):
        await asyncio.gather(*(put(r) for r in rows[i:i+32]))

def pct(values,p):
    return sorted(values)[math.ceil(p*len(values))-1] if values else None

async def store_rtt(store,n=50):
    """Median time in ms of one GET from the driver to the store."""
    times=[]
    await store.put(b'vgate:rtt',b'x')
    for _ in range(n):
        t=time.perf_counter()
        await store.get(b'vgate:rtt')
        times.append((time.perf_counter()-t)*1000)
    return pct(times,.5)

async def cpu_seconds(client,url,store):
    """CPU seconds used so far by all checkers together and by Redis."""
    async def checker(u):
        async with client.post(u.rstrip('/')+'/cpu',data=b'') as r:
            return float(await r.read()) if r.status==200 else math.nan
    used=sum(await asyncio.gather(*(checker(u) for u in url.split(','))))
    info,_=await store.execute(b'INFO',b'cpu')
    fields=dict(x.split(':',1) for x in info.decode().split('\r\n') if ':' in x)
    return used,float(fields['used_cpu_user'])+float(fields['used_cpu_sys'])

async def trial(client,url,rows,mode,delay,rate,seqs,backend,duration,limit):
    now=time.perf_counter
    samples=[]
    pending=set()
    dropped=0
    start=now()
    n=max(1,round(rate*duration))
    async def send(i,target):
        sid,v,_,g,ref=rows[i%len(rows)]
        t=now()
        packet=make(mode,sid,v,next(seqs[sid]),g)
        edge=(now()-t)*1e6
        try:
            async with client.post(target_url(url,sid),data=packet,headers={
                'X-Delay':str(delay)}) as res:
                data=await res.read()
                if res.status!=200:
                    return
                vote,hold,rpc,size,guard,guard_size,local=RESULT.unpack(data)
                if bool(local)!=(backend=='local'):
                    raise RuntimeError('wrong replay backend')
                samples.append(((now()-target)*1000,(t-target)*1000,edge,hold,rpc,
                                size,len(packet)+len(data),int(vote!=ref),guard,guard_size))
        except (aiohttp.ClientError,OSError,TimeoutError,struct.error):
            return
    for i in range(n):
        target=start+i/rate
        await until(target)
        if len(pending)>=limit:
            dropped+=1
            continue
        task=asyncio.create_task(send(i,target))
        pending.add(task)
        task.add_done_callback(pending.discard)
    if pending:
        await asyncio.gather(*pending)
    elapsed=max(duration,now()-start)
    count=len(samples)
    lat,late,edge,hold,rpc,size,body,wrong,guard,guard_size=zip(*samples) if count else ((),)*10
    sent=[a-b for a,b in zip(lat,late)]
    mean=lambda a: sum(a)/count if count else None
    return dict(mode=mode,delay_ms=delay,rate=rate,offered=n,completed=count,
                dropped=dropped,errors=n-count-dropped,achieved_rps=count/elapsed,
                p50_ms=pct(lat,.5),p95_ms=pct(lat,.95),p99_ms=pct(lat,.99),
                start_lag_p99_ms=pct(late,.99),
                sent_p50_ms=pct(sent,.5),sent_p95_ms=pct(sent,.95),sent_p99_ms=pct(sent,.99),edge_us=mean(edge),hold=mean(hold),
                store_rpc=mean(rpc),resp_bytes=mean(size),http_body_bytes=mean(body),
                replay=backend,admission_rpc=mean(guard),admission_bytes=mean(guard_size),
                total_rpc=mean([a+b for a,b in zip(guard,rpc)]),mismatches=sum(wrong))

async def replace_session(client,url,store,backend,old,new,v,d,q,window=1):
    """Revoke old, register new. Do not hand out new if this raises."""
    claimed=await rotate(store,old,new,v,d,q,window)
    if backend=='local' and claimed:
        # Redis alone cannot stop an owner that decides from memory.
        revoke_url=target_url(url,old).removesuffix('/check')+'/revoke'
        async with client.post(revoke_url,data=revocation(old)) as r:
            if r.status!=200 or await r.read()!=bytes([1]):
                raise RuntimeError('owner did not confirm revocation')

async def faults(client,url,store,backend,window):
    sid=randbits(64)
    await provision(store,sid,2,2,0,window)
    good=make('summary',sid,2,40,'RA')
    async def send(packet,to=sid):
        async with client.post(target_url(url,to),data=packet,headers={
            'X-Expected':packet[:HEADER.size].hex()}) as r:
            return r.status,await r.read()
    for bad in (good[:HEADER.size],make('summary',sid,1,3,'RA'),
                good[:-1]+bytes([good[-1]^1])):
        if await send(bad)!=(503,b'HOLD'):
            raise RuntimeError('unsafe fault handling')
    code,data=await send(good)
    if code!=200 or RESULT.unpack(data)[-1]!=(backend=='local'):
        raise RuntimeError('check signing key, store and replay backend')
    for stale in (good,make('summary',sid,2,1,'RA')):
        if await send(stale)!=(503,b'HOLD'):
            raise RuntimeError('replay was accepted')
    new=randbits(64)
    await replace_session(client,url,store,backend,sid,new,2,2,0,window)
    # Numbers the old session never used, below and above its last one.
    for unused in (39,41):
        if await send(make('summary',sid,2,unused,'RA'))!=(503,b'HOLD'):
            raise RuntimeError('revoked session was accepted')
    if (await send(make('summary',new,2,1,'RA'),new))[0]!=200:
        raise RuntimeError('replacement session was refused')

async def prime(client,url,rows,seqs):
    # Install ownership before randomizing methods. Excluded from timed samples.
    async def one(row):
        sid,v,_,g,ref=row
        async with client.post(target_url(url,sid),data=make('raw',sid,v,next(seqs[sid]),g)) as res:
            if res.status!=200 or RESULT.unpack(await res.read())[0]!=ref:
                raise RuntimeError('cannot initialize local ownership')
    for i in range(0,len(rows),32):
        await asyncio.gather(*(one(row) for row in rows[i:i+32]))

async def run_all(args,url,store):
    out=Path(args.out)
    out.parent.mkdir(exist_ok=True,parents=True)
    rng=random.Random(args.seed)
    writer=None
    bad=0
    if args.client=='raw':
        session=RawClient()
    else:
        session=aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
            connector=aiohttp.TCPConnector(limit=args.limit))
    async with session as client:
        await faults(client,url,store,args.replay,args.window)
        rtt=await store_rtt(store)
        with out.open('x',newline='') as f:
            for d in args.gaps:
                rows=list(workload(args.n,args.seed,d,args.dist))
                await prepare(store,rows,args.window)
                seqs={r[0]:counter(1) for r in rows}
                if args.replay=='local':
                    await prime(client,url,rows,seqs)
                for delay in args.delay:
                    for rate in args.rate:
                        for rep in range(args.repeat):
                            order=list(MODES if args.replay=='redis' else MODES[:-1])
                            rng.shuffle(order)
                            for mode in order:
                                config=(client,url,rows,mode,delay,rate,seqs,args.replay)
                                if args.warm:
                                    await trial(*config,args.warm,args.limit)
                                began=time.perf_counter()
                                before=await cpu_seconds(client,url,store) if args.cpu else None
                                r=await trial(*config,args.seconds,args.limit)
                                cores=[None,None]
                                if before:
                                    after=await cpu_seconds(client,url,store)
                                    took=time.perf_counter()-began
                                    cores=[(b-a)/took for a,b in zip(before,after)]
                                r.update(d=d,repeat=rep,site=args.site,seed=args.seed,
                                         dist=args.dist,seconds=args.seconds,warm=args.warm,
                                         replicas=args.replicas,n=args.n,window=args.window,targets=len(url.split(",")),
                                         store_rtt_ms=rtt,checker_cpus=cores[0],redis_cpus=cores[1],client=args.client)
                                if writer is None:
                                    writer=csv.DictWriter(f,fieldnames=r)
                                    writer.writeheader()
                                writer.writerow(r)
                                f.flush()
                                print(json.dumps(r),flush=True)
                                bad+=r['errors']+r['dropped']+r['mismatches']
    if bad:
        raise SystemExit(f'{bad} failed or incorrect requests, check CSV')

async def main(args):
    server=None
    runners=[]
    addr=args.store
    url=args.url
    if not addr:
        if url:
            raise ValueError('remote tests need --store')
        server,addr=await fixture()
    if not url:
        hosts=[]
        for _ in range(args.replicas):
            runner=web.AppRunner(app(addr,args.replay,args.timeout_ms,args.window),access_log=None)
            await runner.setup()
            await web.TCPSite(runner,'127.0.0.1',0).start()
            runners.append(runner)
            hosts.append('http://127.0.0.1:'+str(runner.addresses[0][1]))
        url=','.join(hosts)
    store=Store(addr)
    try:
        await run_all(args,url,store)
    finally:
        store.close()
        for runner in runners:
            await runner.cleanup()
        if server:
            server.close()
            await server.wait_closed()

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--store',default=os.getenv('STORE'))
    p.add_argument('--url',default=os.getenv('URL'))
    p.add_argument('--site',default='local')
    p.add_argument('--replicas',type=int,default=1)
    p.add_argument('--rate',type=float,nargs='+',default=[50])
    p.add_argument('--gaps',type=int,nargs='+',default=[2,8])
    p.add_argument('--delay',type=float,nargs='+',default=[0,10])
    p.add_argument('--seconds',type=float,default=1)
    p.add_argument('--warm',type=float,default=0)
    p.add_argument('--repeat',type=int,default=1)
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--limit',type=int,default=512)
    p.add_argument('--dist',choices=['synthetic','browse'],default='synthetic')
    p.add_argument('--n',type=int,default=4000)
    p.add_argument('--out',default='runs/local.csv')
    p.add_argument('--replay',choices=['redis','local'],default=os.getenv('REPLAY','redis'))
    p.add_argument('--timeout-ms',type=int,default=1000,help='embedded service deadline')
    p.add_argument('--client',choices=['aiohttp','raw'],default='aiohttp',help='raw costs less CPU, for load sweeps')
    p.add_argument('--cpu',action='store_true',help='record CPU use of checkers and Redis')
    p.add_argument('--window',type=int,choices=(1,32),default=int(os.getenv('WINDOW','1')))
    a=p.parse_args()
    if a.url and len(os.getenv('VGATE_KEY',''))<32:
        p.error('set VGATE_KEY to match service')
    if a.replicas<1:
        p.error('replicas must be positive')
    if a.url:
        hosts=a.url.split(',')
        if len(hosts)!=len(set(hosts)) or (len(hosts)!=a.replicas and
                (a.replay=='local' or len(hosts)!=1)):
            p.error('supply one distinct direct URL per owner in a stable order')
    if (min(a.rate)<=0 or not 1<=min(a.gaps)<=max(a.gaps)<=64 or
        min(a.repeat,a.seconds,a.n,a.limit)<=0 or a.warm<0 or a.n>=2**24):
        p.error('invalid workload bounds')
    asyncio.run(main(a))
