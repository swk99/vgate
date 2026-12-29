"""Internal replay only. Server-side admission precedes all decision paths."""
import asyncio, os, hmac, struct, time
from functools import lru_cache
from aiohttp import web
from storage import Store, injected
from replay import Admission, CLAIM
from summary import DFA, BLOCK, MASKS, encode, classify, state
from gate import ABC

MODES=('log','state','raw','none','contains','summary','fused')
# policy id, session, snapshot version, sequence, gap length, mode
HEADER=struct.Struct('!BQIQBB')
POLICY=2
# Marker byte, session. Its length and marker keep it distinct from check packets.
REVOKE=struct.Struct('!BQ')
RESULT=struct.Struct('!BBBIBIB')
SECRET=os.environ['VGATE_KEY'].encode() if os.getenv('VGATE_KEY') else os.urandom(32)

def pack(g):
    n=0
    for x in g:
        n=(n<<2)|ABC.index(x)
    return n.to_bytes((len(g)+3)//4,'big')

def unpack(data,d):
    n=int.from_bytes(data,'big')
    if len(data)!=(d+3)//4 or n>=1<<(2*d):
        raise ValueError()
    return ''.join(ABC[(n>>(2*i))&3] for i in reversed(range(d)))

def key(sid,v,kind):
    return b'vgate:1:'+struct.pack('!QI',sid,v)+kind

def header(mode,sid,v,seq,d):
    return HEADER.pack(POLICY,sid,v,seq,d,MODES.index(mode))

def sign(h,payload):
    return h+payload+hmac.digest(SECRET,h+payload,'sha256')[:16]

def make(mode,sid,v,seq,g):
    h=header(mode,sid,v,seq,len(g))
    if mode=='raw':
        data=pack(g)
    elif mode=='contains':
        data=bytes(['A' in g])
    elif mode=='summary':
        data=bytes([encode(g)])
    else:
        data=b''
    return sign(h,data)

def revocation(sid):
    return sign(REVOKE.pack(255,sid),b'')

async def revoke(packet,admission):
    h=packet[:REVOKE.size]
    if len(packet)!=REVOKE.size+16 or not hmac.compare_digest(packet,sign(h,b'')):
        raise ValueError()
    marker,sid=REVOKE.unpack(h)
    if marker!=255:
        raise ValueError()
    return await admission.drop(sid)

@lru_cache(maxsize=16384)
def infer(q,d,bit):
    # Keep the existential "seen A" constraint across the whole gap.
    possible={(q,False)}
    for _ in range(d):
        possible={(DFA[s][x],seen or x==2) for s,seen in possible
                  for x in range(4) if bit!=0 or x!=2}
    votes={classify(s,0) for s,seen in possible if bit is None or bit==seen}
    return next(iter(votes)) if len(votes)==1 else None

async def evaluate(packet,admission,delay):
    if len(packet)<HEADER.size+16:
        raise ValueError()
    h,data=packet[:HEADER.size],packet[HEADER.size:-16]
    if not hmac.compare_digest(packet,sign(h,data)):
        raise ValueError()
    policy,sid,v,seq,d,m=HEADER.unpack(h)
    if policy!=POLICY or not 1<=d<=64 or seq==0 or m>=len(MODES):
        raise ValueError()
    mode=MODES[m]
    if mode=='raw':
        gap=unpack(data,d)
    elif mode=='summary':
        if len(data)!=1 or data[0]>=len(MASKS):
            raise ValueError()
    elif mode=='contains':
        if data not in (bytes([0]),bytes([1])):
            raise ValueError()
    elif data:
        raise ValueError()
    q,guard_rpc,guard_bytes=await admission.claim(sid,v,d,seq,delay,
        key(sid,v,b's') if mode=='fused' else None)
    if q>=len(DFA):
        raise ValueError()
    hold=False
    vote=classify(q,0) if mode=='fused' else None
    if mode=='raw':
        vote=classify(state(gap,q),0)
    elif mode=='summary':
        vote=classify(q,data[0])
    elif mode in ('contains','none'):
        vote=infer(q,d,data[0] if data else None)
    size=rpc=0
    if vote is None:
        hold=mode in ('none','contains')
        if delay:
            await injected(delay)
        value,size=await admission.store.get(key(sid,v,b's' if mode=='state' else b'g'))
        rpc=1
        if mode=='state':
            if len(value)!=1 or value[0]>=len(DFA):
                raise ValueError()
            vote=classify(value[0],0)
        else:
            if len(value)!=d:
                raise ValueError()
            vote=classify(state(value.decode('ascii'),q),0)
    return RESULT.pack(vote,hold,rpc,size,guard_rpc,guard_bytes,admission.kind=='local')

def app(addr,backend="redis",timeout_ms=1000,window=1):
    store=Store(addr)
    admission=Admission(store,backend,window)
    async def check(request):
        try:
            packet=await request.read()
            delay=float(request.headers.get('X-Delay','0'))
            if not 0<=delay<=1000:
                raise ValueError()
            async with asyncio.timeout(timeout_ms/1000):
                result=await evaluate(packet,admission,delay)
            return web.Response(body=result)
        except (ValueError,KeyError,EOFError,OSError,struct.error):
            return web.Response(status=503,text='HOLD')
    async def forget(request):
        try:
            async with asyncio.timeout(timeout_ms/1000):
                held=await revoke(await request.read(),admission)
            return web.Response(body=bytes([held]))
        except (ValueError,EOFError,OSError):
            return web.Response(status=503,text='HOLD')
    async def preload(app):
        # Optional. Without it the first decisions fall back to EVAL.
        try:
            await store.load(CLAIM)
        except (ValueError,EOFError,OSError):
            pass
    async def ready(request):
        return web.Response(text='ready')
    async def cpu(request):
        # CPU seconds used so far, read by the driver around each measurement.
        return web.Response(text=repr(time.process_time()))
    async def cleanup(app):
        store.close()
    a=web.Application(client_max_size=512)
    a.router.add_post('/check',check)
    a.router.add_post('/revoke',forget)
    a.router.add_get('/health',ready)
    a.router.add_post('/cpu',cpu)
    a.on_startup.append(preload)
    a.on_cleanup.append(cleanup)
    return a

if __name__=='__main__':
    if len(os.getenv('VGATE_KEY',''))<32:
        raise SystemExit('Set a private VGATE_KEY of at least 32 bytes')
    web.run_app(app(os.getenv('STORE','127.0.0.1:6379'),os.getenv('REPLAY','redis'),
                    int(os.getenv('TIMEOUT_MS','1000')),int(os.getenv('WINDOW','1'))),host=os.getenv('BIND','127.0.0.1'),
                port=8080,access_log=None)
