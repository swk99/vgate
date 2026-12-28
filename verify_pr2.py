import asyncio, json, os, secrets, sys, statistics, csv
from pathlib import Path
from aiohttp import ClientSession
from storage import Store
from replay import provision
from service import make, RESULT

async def check(phase):
    backend=os.environ['REPLAY']
    store=Store(os.environ['STORE'])
    file=Path('runs',backend+'.json')
    async with ClientSession() as client:
        async def send(sid,seq):
            data=make('summary',sid,1,seq,'RA')
            async with client.post(os.environ['URL']+'/check',data=data) as r:
                body=await r.read()
                if r.status==503 and body==b'HOLD':
                    return 0
                assert r.status==200 and RESULT.unpack(body)[0]==1, (r.status,body)
                return 1
        if phase=='before':
            old=secrets.randbits(64)
            await provision(store,old,1,2,0,32)
            assert await send(old,40)==1
            votes=await asyncio.gather(*(send(old,39) for i in range(200)))
            print('RACE',backend,sum(votes),votes.count(0),flush=True)
            assert sum(votes)==1
            file.write_text(json.dumps(old))
        else:
            old=json.loads(file.read_text())
            fresh=secrets.randbits(64)
            await provision(store,fresh,1,2,0,32)
            assert await send(fresh,1)==1
            replay=await send(old,39)
            unobserved=await send(old,38)
            print('RESTART',backend,'new_id_ok',1,'duplicate',replay,'old_unseen',unobserved,flush=True)
            assert replay==0
            assert unobserved==int(backend=='redis')
    store.close()

def report():
    rows=list(csv.DictReader(open('runs/bench.csv')))
    assert len(rows)==21
    for mode,rpc in [('fused',1),('summary',1),('state',2)]:
        group=[r for r in rows if r['mode']==mode]
        assert len(group)==3 and all(float(r['total_rpc'])==rpc for r in group)
        print('RESULT',mode,rpc,statistics.median(float(r['p50_ms']) for r in group))
    print('TOTAL',sum(int(r['completed']) for r in rows),sum(int(r['mismatches']) for r in rows))

if __name__=='__main__':
    if sys.argv[1]=='report':
        report()
    else:
        asyncio.run(check(sys.argv[1]))
