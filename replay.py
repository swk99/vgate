"""Admission for immutable, single-use benchmark session IDs."""
import asyncio
import struct
import time

# Fixed-width big-endian values avoid floating point conversions in Lua.
# Each provisioned value is version(4), gap length(1), q(1), high water(8).
CLAIM = b"""
local r = redis.call('GET',KEYS[1])
if not r or #r ~= 14 or string.sub(r,1,5) ~= ARGV[1] then return '' end
if ARGV[2] <= string.sub(r,7) then return '' end
local nextval = string.sub(r,1,6) .. ARGV[2]
if ARGV[3] == 'local' then nextval = 'owned' end
redis.call('SET',KEYS[1],nextval,'XX','KEEPTTL')
return string.sub(r,6,6)
"""

def sid_key(sid):
    return b'vgate:admit:v2:'+struct.pack('!Q',sid)

async def provision(store,sid,v,d,q):
    result,_=await store.execute(b'SET',sid_key(sid),struct.pack('!IBBQ',v,d,q,0),
                                 b'NX',b'EX',b'86400')
    if result:
        raise ValueError('session already exists')

class Admission:
    def __init__(self,store,kind='redis'):
        if kind not in ('redis','local'):
            raise ValueError('bad replay backend')
        self.kind=kind
        self.store=store
        self.owned={}
        self.locks=[asyncio.Lock() for _ in range(128)]

    async def claim(self,sid,v,d,seq,delay):
        if self.kind=='redis':
            return await self.remote(sid,v,d,seq,delay)
        # One owner per immutable snapshot. Redis tombstones the session even
        # if the owning process later disappears. Never re-initialize on miss.
        async with self.locks[sid%len(self.locks)]:
            if sid not in self.owned:
                q,n,size=await self.remote(sid,v,d,seq,delay)
                self.owned[sid]=(v,d,seq,q,time.monotonic()+43200)
                return q,n,size
            version,length,last,q,expiry=self.owned[sid]
            if (v,d)!=(version,length) or seq<=last or time.monotonic()>=expiry:
                raise ValueError('invalid local sequence')
            self.owned[sid]=(v,d,seq,q,expiry)
            return q,0,0

    async def remote(self,sid,v,d,seq,delay):
        if delay:
            await asyncio.sleep(delay/1000)
        data,size=await self.store.execute(b'EVAL',CLAIM,b'1',sid_key(sid),
            struct.pack('!IB',v,d),struct.pack('!Q',seq),self.kind.encode())
        if len(data)!=1:
            raise ValueError('unknown, stale or already owned')
        return data[0],1,size
