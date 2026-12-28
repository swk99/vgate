"""Pooled RESP2 SET/GET client and a loopback-only test double."""
import asyncio, os

def command(*args):
    return b'*%d\r\n'%len(args)+b''.join(b'$%d\r\n'%len(a)+a+b'\r\n' for a in args)

async def blob(r):
    line = await r.readuntil(b'\r\n')
    if line == b'+OK\r\n':
        return b'', len(line)
    if not line.startswith(b'$') or not 0 <= int(line[1:]) <= 65536:
        raise ValueError("missing or invalid record")
    data = await r.readexactly(int(line[1:])+2)
    return data[:-2], len(line)+len(data)

class Store:
    def __init__(self, addr):
        self.host, port = addr.rsplit(':',1)
        self.port = int(port)
        self.idle = []
        self.lock = asyncio.Semaphore(128)

    async def execute(self,*args):
        data = command(*args)
        async with asyncio.timeout(5), self.lock:
            if self.idle:
                r,w = self.idle.pop()
            else:
                r,w = await asyncio.open_connection(self.host,self.port)
                if os.getenv('REDIS_PASSWORD'):
                    w.write(command(b'AUTH', os.environ['REDIS_PASSWORD'].encode()))
                    try:
                        await blob(r)
                    except BaseException:
                        w.close()
                        raise
            try:
                w.write(data)
                await w.drain()
                value,size = await blob(r)
                self.idle.append((r,w))
                return value,len(data)+size
            except BaseException:
                w.close()
                raise

    async def put(self,key,value):
        await self.execute(b'SET', key,value,b'EX',b'86400')

    async def get(self,key):
        return await self.execute(b'GET',key)

    def close(self):
        for _,w in self.idle:
            w.close()
        self.idle.clear()

async def fixture():
    records = {}
    async def serve(r,w):
        try:
            while True:
                n = int((await r.readuntil(b'\r\n'))[1:])
                op,k,*args = [(await blob(r))[0] for _ in range(n)]
                if op==b'AUTH':
                    w.write(b'+OK\r\n')
                elif op==b'EVAL':
                    # Test double only. Model replay.CLAIM as one event-loop step.
                    _,session,context,seq,backend=args
                    row=records.get(session,b'')
                    answer=b''
                    if len(row)==14 and row[:5]==context and seq>row[6:]:
                        answer=row[5:6]
                        records[session]=b'owned' if backend==b'local' else row[:6]+seq
                    w.write(command(answer)[4:])
                elif op==b'SET' and b'NX' in args[1:] and k in records:
                    w.write(b'$-1\r\n')
                elif op==b'SET':
                    records[k]=args[0]
                    w.write(b'+OK\r\n')
                elif op==b'GET' and k in records:
                    w.write(command(records[k])[4:])
                else:
                    w.write(b'$-1\r\n')
                await w.drain()
        except (EOFError,ConnectionError):
            pass
        finally:
            w.close()
    server=await asyncio.start_server(serve,'127.0.0.1',0)
    return server, '127.0.0.1:%d'%server.sockets[0].getsockname()[1]
