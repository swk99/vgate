"""Sample actual observed sequence gaps from a primary and its asynchronous replica."""
import asyncio, csv, sys, time, secrets
from storage import Store

async def probe(primary,replica,rate,seconds):
    a,b=Store(primary),Store(replica)
    k=b'vgate:probe:'+secrets.token_hex(12).encode()
    out=csv.writer(sys.stdout)
    out.writerow(['elapsed_s','committed','observed','d','read_ms'])
    try:
        await a.put(k,b'0')
        for _ in range(100):
            try:
                await b.get(k)
                break
            except ValueError:
                await asyncio.sleep(.1)
        else:
            raise RuntimeError('replica did not see initial marker')
        latest=0
        start=time.perf_counter()
        async def writer():
            nonlocal latest
            for i in range(1,int(rate*seconds)+1):
                await asyncio.sleep(max(0,start+i/rate-time.perf_counter()))
                await a.put(k,str(i).encode())
                latest=i
        async def reader():
            while time.perf_counter()-start<seconds:
                t=time.perf_counter()
                before=latest
                val=int((await b.get(k))[0])
                out.writerow([t-start,before,val,max(0,before-val),(time.perf_counter()-t)*1000])
                await asyncio.sleep(.005)
        await asyncio.gather(writer(),reader())
    finally:
        a.close()
        b.close()

if __name__=='__main__':
    asyncio.run(probe(sys.argv[1],sys.argv[2],float(sys.argv[3]),float(sys.argv[4])))
