"""Admission for immutable, single-use benchmark session IDs."""
import asyncio
import struct
import time

# Fixed-width big-endian values avoid floating point conversions in Lua.
# Each provisioned value is version(4), gap length(1), q(1), high water(8).
# An optional 32-byte history is stored only in the reordered experiment.
CLAIM = b"""
local r = redis.call('GET',KEYS[1])
if not r or #r ~= 14 + tonumber(ARGV[4]) or string.sub(r,1,5) ~= ARGV[1] then return '' end
local last = string.sub(r,7,14)
local seq = ARGV[2]
local bits = string.sub(r,15)
if #bits == 0 then
    if seq <= last then return '' end
else
    -- Compute a capped distance without rounding 64-bit counters.
    local hi,lo = seq,last
    if seq < last then hi,lo = last,seq end
    local delta = 0
    for i=1,8 do
        delta = delta*256 + string.byte(hi,i) - string.byte(lo,i)
        if delta >= 32 then break end
    end
    if seq > last then
        bits = string.sub(string.rep('0',math.min(delta,32)) .. bits,1,32)
        delta = 0
    else
        seq = last
    end
    if delta >= 32 or string.sub(bits,delta+1,delta+1) ~= '0' then return '' end
    bits = string.sub(bits,1,delta) .. '1' .. string.sub(bits,delta+2)
end
local answer = string.sub(r,6,6)
if #KEYS == 2 then
    answer = redis.call('GET',KEYS[2])
    if not answer or #answer ~= 1 then return '' end
end
local nextval = string.sub(r,1,6) .. seq .. bits
if ARGV[3] == 'local' then nextval = 'owned' end
redis.call('SET',KEYS[1],nextval,'XX','KEEPTTL')
return answer
"""

def advance(last,seen,seq,window):
    if seq>last:
        return seq, ((seen << min(seq-last,window)) | 1) & ((1<<window)-1)
    offset=last-seq
    if offset>=window or seen & (1<<offset):
        raise ValueError('duplicate or too old')
    return last,seen | (1<<offset)

def sid_key(sid):
    return b'vgate:admit:v2:'+struct.pack('!Q',sid)

async def provision(store,sid,v,d,q,window=1):
    result,_=await store.execute(b'SET',sid_key(sid),struct.pack('!IBBQ',v,d,q,0)+b'0'*(32 if window==32 else 0),
                                 b'NX',b'EX',b'86400')
    if result:
        raise ValueError('session already exists')

class Admission:
    def __init__(self,store,kind='redis',window=1):
        if window not in (1,32):
            raise ValueError('bad window')
        self.window=window
        if kind not in ('redis','local'):
            raise ValueError('bad replay backend')
        self.kind=kind
        self.store=store
        self.owned={}
        self.locks=[asyncio.Lock() for _ in range(128)]

    async def claim(self,sid,v,d,seq,delay,state_key=None):
        if self.kind=='redis':
            return await self.remote(sid,v,d,seq,delay,state_key)
        if state_key is not None:
            raise ValueError("fusion requires shared admission")
        # One owner per immutable snapshot. Redis tombstones the session even
        # if the owning process later disappears. Never re-initialize on miss.
        async with self.locks[sid%len(self.locks)]:
            if sid not in self.owned:
                q,n,size=await self.remote(sid,v,d,seq,delay)
                self.owned[sid]=(v,d,seq,1,q,time.monotonic()+43200)
                return q,n,size
            version,length,last,seen,q,expiry=self.owned[sid]
            if (v,d)!=(version,length) or time.monotonic()>=expiry:
                raise ValueError('invalid local sequence')
            last,seen=advance(last,seen,seq,self.window)
            self.owned[sid]=(v,d,last,seen,q,expiry)
            return q,0,0

    async def remote(self,sid,v,d,seq,delay,state_key=None):
        if delay:
            await asyncio.sleep(delay/1000)
        keys=[sid_key(sid)] + ([state_key] if state_key else [])
        data,size=await self.store.execute(b'EVAL',CLAIM,str(len(keys)).encode(),*keys,
            struct.pack('!IB',v,d),struct.pack('!Q',seq),self.kind.encode(),b'32' if self.window==32 else b'0')
        if len(data)!=1:
            raise ValueError('unknown, stale or already owned')
        return data[0],1,size
