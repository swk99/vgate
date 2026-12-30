"""Isolated lab routes. Only synthetic, serial clients. No production identity."""
import random
import sys
import time
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer

from gate import START, TAU, step
from summary import BLOCK
from waf.boundary import OUTPUT, advance, apply_raw, decode, raw

MODES = ("waf", "local", "raw", "boundary")


class Session:
    def __init__(self, mode):
        self.mode = mode
        self.q = self.index = 0
        self.v = START
        self.gap = []
        self.closed = False

    def event(self, x):
        if self.closed:
            return 409, 0
        size = 0
        if self.mode == "local":
            self.v = step(self.v, x)
        if x != "S":
            if self.mode == "boundary":
                self.index = advance(self.index, x)
            if self.mode == "raw":
                self.gap.append(x)
            return 204, 0
        if self.mode == "boundary":
            token = bytes([OUTPUT[self.index]])
            self.q = decode(self.q, token)
            self.index = 0
            size = len(token)
        elif self.mode == "raw":
            data = raw(self.gap)
            self.q = apply_raw(self.q, data, len(self.gap))
            size = len(data)
            self.gap.clear()
        self.closed = self.q == BLOCK or self.v[-1] >= TAU
        return (409 if self.closed else 204), size


class Handler(BaseHTTPRequestHandler):
    sessions = {}

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/ready":
            return self.reply(204)
        parts = self.path.split("/")
        if len(parts) != 4:
            return self.reply(404)
        _, mode, sid, x = parts
        if mode not in MODES or not sid.isdecimal() or x not in tuple("NRAS"):
            return self.reply(400)
        key = (mode, sid)
        if key not in self.sessions:
            self.sessions[key] = Session(mode)
        self.reply(*self.sessions[key].event(x))

    def reply(self, status, size=0):
        self.send_response(status)
        self.send_header("X-Lab-Bytes", str(size))
        self.send_header("Content-Length", "0")
        self.end_headers()


def measure(host, port, crs=True, repeats=5):
    def request(path, marker=False):
        conn = HTTPConnection(host, port, timeout=5)
        begin = time.perf_counter_ns()
        try:
            conn.request("GET", path, headers={"X-Lab-Deny": "yes"} if marker else {})
            r = conn.getresponse()
            r.read()
            return r.status, int(r.getheader("X-Lab-Bytes", "-1")), time.perf_counter_ns()-begin
        finally:
            conn.close()

    for _ in range(60):
        try:
            if request("/ready")[0] == 204:
                break
        except OSError:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("proxy unavailable")
    if crs:
        for mode in MODES:
            # A denied R must never reach the backend. AS alone is allowed.
            for x, expected in zip("RAS", (403, 204, 204)):
                if request(f"/{mode}/0/{x}", x == "R")[0] != expected:
                    raise RuntimeError("WAF marker or ordering control failed")
    print("seed,mode,gap,checks,blocks,bytes,p50_us,p95_us,errors", flush=True)
    for seed in range(repeats):
        order = list(MODES)
        random.Random(seed).shuffle(order)
        for mode in order:
            for d in (0, 2, 8, 64):
                times = []
                blocks = size = errors = 0
                for j in range(10):
                    sid = 1 + seed*10000 + d*100 + j
                    v = START
                    for x in ("N"*d + "S")*3 + "RAS":
                        v = step(v, x)
                        status, count, ns = request(f"/{mode}/{sid}/{x}")
                        expected = 409 if mode != "waf" and x == "S" and v[-1] >= TAU else 204
                        errors += int(status != expected or count < 0)
                        if x == "S":
                            times.append(ns)
                            size += count
                            blocks += status == 409
                times.sort()
                print(seed, mode, d, len(times), blocks, size, times[19]//1000,
                      times[37]//1000, errors, sep=",", flush=True)
                if errors:
                    raise RuntimeError("verdict mismatch")


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        HTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
    else:
        measure(sys.argv[2], 8080)
