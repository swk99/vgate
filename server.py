"""Local toy origin and private, stateless check endpoint for replay."""
import json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from gate import START, TAU, step, symbol, decide

class Demo(BaseHTTPRequestHandler):
    def reply(self,code,msg):
        data=json.dumps({'decision':msg}).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path=='/health':
            return self.reply(200,'ready')
        if self.server.check_only:
            if self.command!='POST' or self.path!='/check':
                return self.reply(404,'unknown')
            try:
                n=int(self.headers['Content-Length'])
                if not 0<n<=1024 or 'Transfer-Encoding' in self.headers:
                    raise ValueError()
                data=self.rfile.read(n)
                if len(data)!=n:
                    raise ValueError()
                result=decide(data.decode('ascii'))
            except (ValueError,TypeError,TimeoutError):
                return self.reply(400,'invalid')
            return self.reply({'ALLOW':200,'BLOCK':403,'HOLD':503}[result],result)
        try:
            x=symbol(self.command,self.path)
        except KeyError:
            return self.reply(404,'unknown')
        # Single local test principal. Only allowed requests reach toy origin.
        with self.server.lock:
            self.server.state=step(self.server.state,x)
            blocked=self.server.state[-1]>=TAU
            if not blocked:
                self.server.origin_calls.append(x)
        self.reply(403 if blocked else 200,'BLOCK' if blocked else 'ALLOW')

    do_POST=do_GET
    def setup(self):
        super().setup()
        self.connection.settimeout(4)

def make(port=8080,check=False,host='127.0.0.1'):
    s=ThreadingHTTPServer((host,port),Demo)
    s.state=START
    s.lock=Lock()
    s.origin_calls=[]
    s.check_only=check
    return s

if __name__=='__main__':
    check=os.getenv('CHECK_ONLY')=='1'
    make(check=check,host='0.0.0.0' if check else '127.0.0.1').serve_forever()
