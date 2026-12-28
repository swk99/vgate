"""Internal replay only. The caller supplies trusted snapshot context."""
import asyncio, os, hmac, struct
from functools import lru_cache
from aiohttp import web
from storage import Store
from summary import DFA, BLOCK, MASKS, encode, classify, state
from gate import ABC

MODES=('log','state','raw','none','contains','summary')
# policy id, session, snapshot version, prefix state, gap length, mode
HEADER=struct.Struct('!BQI3B')
POLICY=1
SECRET=os.getenv('VGATE_KEY','loopback-demo').encode()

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

def header(mode,sid,v,q,d):
    return HEADER.pack(POLICY,sid,v,q,d,MODES.index(mode))

def sign(h,payload):
    return h+payload+hmac.digest(SECRET,h+payload,'sha256')[:16]

def make(mode,sid,v,q,g):
    h=header(mode,sid,v,q,len(g))
    if mode=='raw':
        data=pack(g)
    elif mode=='contains':
        data=bytes(['A' in g])
    elif mode=='summary':
        data=bytes([encode(g)])
    else:
        data=b''
    return sign(h,data)

@lru_cache(maxsize=16384)
def infer(q,d,bit):
    # Keep the existential "seen A" constraint across the whole gap.
    possible={(q,False)}
    for _ in range(d):
        possible={(DFA[s][x],seen or x==2) for s,seen in possible
                  for x in range(4) if bit!=0 or x!=2}
    votes={classify(s,0) for s,seen in possible if bit is None or bit==seen}
    return next(iter(votes)) if len(votes)==1 else None

async def evaluate(packet,store,delay):
    if len(packet)<HEADER.size+16:
        raise ValueError()
    h,data=packet[:HEADER.size],packet[HEADER.size:-16]
    if not hmac.compare_digest(packet,sign(h,data)):
        raise ValueError()
    policy,sid,v,q,d,m=HEADER.unpack(h)
    if policy!=POLICY or not 1<=d<=64 or q>=len(DFA) or m>=len(MODES):
        raise ValueError()
    mode=MODES[m]
    hold=False
    if mode=='raw':
        vote=classify(state(unpack(data,d),q),0)
    elif mode=='summary':
        if len(data)!=1 or data[0]>=len(MASKS):
            raise ValueError()
        vote=classify(q,data[0])
    elif mode=='contains':
        if data not in (b'\0',b'\1'):
            raise ValueError()
        vote=infer(q,d,data[0])
    else:
        if data:
            raise ValueError()
        vote=infer(q,d,None) if mode=='none' else None
    size=rpc=0
    if vote is None:
        hold=mode in ('none','contains')
        if delay:
            await asyncio.sleep(delay/1000)
        value,size=await store.get(key(sid,v,b's' if mode=='state' else b'g'))
        rpc=1
        if mode=='state':
            if len(value)!=1 or value[0]>=len(DFA):
                raise ValueError()
            vote=classify(value[0],0)
        else:
            if len(value)!=d:
                raise ValueError()
            vote=classify(state(value.decode('ascii'),q),0)
    return struct.pack('!BBBI',vote,hold,rpc,size)

def app(addr):
    store=Store(addr)
    async def check(request):
        try:
            packet=await request.read()
            # Expected header is supplied independently by the trusted replay driver.
            if packet[:HEADER.size]!=bytes.fromhex(request.headers['X-Expected']) or len(packet)<HEADER.size:
                raise ValueError()
            delay=float(request.headers.get('X-Delay','0'))
            if not 0<=delay<=1000:
                raise ValueError()
            result=await evaluate(packet,store,delay)
            return web.Response(body=result)
        except (ValueError,KeyError,EOFError,OSError,struct.error):
            return web.Response(status=503,text='HOLD')
    async def ready(request):
        return web.Response(text='ready')
    async def cleanup(app):
        store.close()
    a=web.Application(client_max_size=512)
    a.router.add_post('/check',check)
    a.router.add_get('/health',ready)
    a.on_cleanup.append(cleanup)
    return a

if __name__=='__main__':
    web.run_app(app(os.getenv('STORE','127.0.0.1:6379')),host=os.getenv('BIND','127.0.0.1'),
                port=8080,access_log=None)
