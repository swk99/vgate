"""Open-loop HTTP replay with target-time latencies. See README for protocol."""
import argparse, asyncio, csv, math, os, random, struct, time, json
from pathlib import Path
from secrets import randbits
import aiohttp
from aiohttp import web
from service import MODES, app, make, header, key, state, HEADER
from storage import Store, fixture
from bench import sessions
from gate import run, TAU

def workload(n,seed,d,dist):
    rng=random.Random(seed)
    base=randbits(40)<<24
    for i,(_,s) in enumerate(sessions(n,seed)):
        if dist=='browse':
            seq=''.join(rng.choices('NRAS',weights=[70,20,7,3],k=10+d))
        else:
            seq=s[:-1].rjust(d,'N')
        prefix,g=seq[:-d],seq[-d:]
        yield base+i,1,state(prefix),g,run(seq+'S')[-1]>=TAU

async def prepare(store,rows):
    async def put(row):
        sid,v,q,g,_=row
        await store.put(key(sid,v,b'g'),g.encode())
        await store.put(key(sid,v,b's'),bytes([state(g,q)]))
    for i in range(0,len(rows),32):
        await asyncio.gather(*(put(r) for r in rows[i:i+32]))

def pct(values,p):
    return sorted(values)[math.ceil(p*len(values))-1] if values else None

async def trial(client,url,rows,mode,delay,rate,duration,limit):
    now=time.perf_counter
    samples=[]
    pending=set()
    dropped=0
    start=now()
    n=max(1,round(rate*duration))
    async def send(i,target):
        sid,v,q,g,ref=rows[i%len(rows)]
        t=now()
        packet=make(mode,sid,v,q,g)
        edge=(now()-t)*1e6
        try:
            async with client.post(url+'/check',data=packet,headers={
                'X-Expected':header(mode,sid,v,q,len(g)).hex(),'X-Delay':str(delay)}) as res:
                data=await res.read()
                if res.status!=200:
                    return
                vote,hold,rpc,size=struct.unpack('!BBBI',data)
                samples.append(((now()-target)*1000,(t-target)*1000,edge,hold,rpc,
                                size,len(packet)+len(data),int(vote!=ref)))
        except (aiohttp.ClientError,TimeoutError,struct.error):
            return
    for i in range(n):
        target=start+i/rate
        await asyncio.sleep(max(0,target-now()))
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
    lat,late,edge,hold,rpc,size,body,wrong=zip(*samples) if count else ((),)*8
    mean=lambda a: sum(a)/count if count else None
    return dict(mode=mode,delay_ms=delay,rate=rate,offered=n,completed=count,
                dropped=dropped,errors=n-count-dropped,achieved_rps=count/elapsed,
                p50_ms=pct(lat,.5),p95_ms=pct(lat,.95),p99_ms=pct(lat,.99),
                start_lag_p99_ms=pct(late,.99),edge_us=mean(edge),hold=mean(hold),
                store_rpc=mean(rpc),resp_bytes=mean(size),http_body_bytes=mean(body),
                mismatches=sum(wrong))

async def faults(client,url):
    h=header('summary',1,2,0,2)
    good=make('summary',1,2,0,'RA')
    for bad in (h,make('summary',1,1,0,'RA'),make('summary',2,2,0,'RA'),
                good[:-1]+bytes([good[-1]^1]),make('contains',1,2,0,'RA')):
        async with client.post(url+'/check',data=bad,headers={'X-Expected':h.hex()}) as r:
            if r.status!=503 or await r.text()!='HOLD':
                raise RuntimeError('unsafe fault handling')

async def run_all(args,url,store):
    out=Path(args.out)
    out.parent.mkdir(exist_ok=True,parents=True)
    rng=random.Random(args.seed)
    writer=None
    bad=0
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
             connector=aiohttp.TCPConnector(limit=args.limit)) as client:
        await faults(client,url)
        with out.open('x',newline='') as f:
            for d in args.gaps:
                rows=list(workload(args.n,args.seed,d,args.dist))
                await prepare(store,rows)
                for delay in args.delay:
                    for rate in args.rate:
                        for rep in range(args.repeat):
                            order=list(MODES)
                            rng.shuffle(order)
                            for mode in order:
                                config=(client,url,rows,mode,delay,rate)
                                if args.warm:
                                    await trial(*config,args.warm,args.limit)
                                r=await trial(*config,args.seconds,args.limit)
                                r.update(d=d,repeat=rep,site=args.site,seed=args.seed,
                                         dist=args.dist,seconds=args.seconds,warm=args.warm,
                                         replicas=args.replicas,n=args.n)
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
    server=runner=None
    addr=args.store
    url=args.url
    if not addr:
        if url:
            raise ValueError('remote tests need --store')
        server,addr=await fixture()
    if not url:
        runner=web.AppRunner(app(addr),access_log=None)
        await runner.setup()
        await web.TCPSite(runner,'127.0.0.1',0).start()
        url='http://127.0.0.1:'+str(runner.addresses[0][1])
    store=Store(addr)
    try:
        await run_all(args,url,store)
    finally:
        store.close()
        if runner:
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
    a=p.parse_args()
    if (min(a.rate)<=0 or not 1<=min(a.gaps)<=max(a.gaps)<=64 or
        min(a.repeat,a.seconds,a.n,a.limit)<=0 or a.warm<0 or a.n>=2**24):
        p.error('invalid workload bounds')
    asyncio.run(main(a))
