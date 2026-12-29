"""Small keep-alive HTTP client, so the load sweep saturates the checker first.

It offers only what experiment.trial uses. aiohttp's client costs about as much
CPU per request as a checker, which would hide the checker's own limit.
"""
import asyncio
from urllib.parse import urlsplit

class Connection(asyncio.Protocol):
    def __init__(self):
        self.data=b''
        self.reply=None

    def connection_made(self,transport):
        self.transport=transport

    def data_received(self,data):
        self.data+=data
        end=self.data.find(b'\r\n\r\n')
        if end<0:
            return
        head=self.data[:end].lower()
        at=head.find(b'content-length:')
        try:
            size=int(head[at+15:].split(b'\r\n',1)[0]) if at>=0 else -1
            status=int(head[9:12])
        except ValueError:
            size=-1
        if size<0:
            self.transport.abort()
            return
        if len(self.data)>=end+4+size:
            body=self.data[end+4:end+4+size]
            self.data=b''
            if self.reply and not self.reply.done():
                self.reply.set_result((status,body))

    def connection_lost(self,exc):
        if self.reply and not self.reply.done():
            self.reply.set_exception(TimeoutError('connection lost'))

class Reply:
    def __init__(self,client,url,data,headers):
        self.args=client,url,data,headers

    async def __aenter__(self):
        client,url,data,headers=self.args
        idle=client.idle.setdefault(url,[])
        while idle:
            c=idle.pop()
            if not c.transport.is_closing():
                break
        else:
            u=urlsplit(url)
            _,c=await client.loop.create_connection(Connection,u.hostname,u.port or 80)
        u=urlsplit(url)
        c.reply=client.loop.create_future()
        extra=''.join(f'{k}: {v}\r\n' for k,v in (headers or {}).items())
        c.transport.write((f'POST {u.path} HTTP/1.1\r\nHost: {u.netloc}\r\n{extra}'
                           f'Content-Length: {len(data)}\r\n\r\n').encode()+data)
        guard=client.loop.call_later(client.timeout,c.transport.abort)
        try:
            self.status,self.body=await c.reply
        except BaseException:
            c.transport.abort()
            raise
        finally:
            guard.cancel()
        idle.append(c)
        return self

    async def __aexit__(self,*_):
        return False

    async def read(self):
        return self.body

class RawClient:
    def __init__(self,timeout=10):
        self.timeout=timeout
        self.idle={}

    async def __aenter__(self):
        self.loop=asyncio.get_running_loop()
        return self

    async def __aexit__(self,*_):
        for conns in self.idle.values():
            for c in conns:
                c.transport.close()

    def post(self,url,data,headers=None):
        return Reply(self,url,data,headers)
