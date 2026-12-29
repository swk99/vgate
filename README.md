# VGate • partial session visibility lab

A research replay harness for one question: when the next operation is S, can a checker reproduce the complete reference decision without reading a missing segment? The policy is hand-written. Decision agreement is not evidence of intrusion prevention.

## Run locally

Python 3.12. From the repository root, activate a fresh environment and run:

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python summary.py
python experiment.py --out runs/first.csv
```

Without --store the driver starts a loopback HTTP service and a minimal in-memory RESP2 test double. It runs all six methods at gaps 2 and 8 with 0 and 10 ms added per store read. For a real local Redis and separate processes:

```sh
mkdir -p runs
export VGATE_KEY=$(openssl rand -hex 32)
export LOCAL_UID=$(id -u) LOCAL_GID=$(id -g)
docker compose --profile bench build
docker compose run --rm load --delay 0 5 30 --warm 1 --seconds 5 --rate 100 --out runs/docker.csv
docker compose down
```

On Windows PowerShell create the folder with `New-Item -Type Directory -Force runs` and set `$env:VGATE_KEY = [guid]::NewGuid().ToString("N")` once per lab run. Omit the UID/GID export. Use a fresh output name per invocation. There are no published Compose ports. [GKE instructions](deploy/README.md) are separate and optional. No cloud resources are created by the local commands.

## Seven methods (six with local ownership)

All methods use the same server-owned prefix checkpoint, session/version and fixed upcoming S. The edge builds the message during timed replay. Only the test harness knows the complete reference. The store is loaded with immutable, versioned records before measurement.

|CLI result|Information or action|Recovery RPCs only|
|---|---|---|
|log|One GET of the entire missing segment as ASCII symbols|1|
|state|Synchronous GET of the 6-bit pre-S DFA state stored in one byte|1|
|fused|Read the same post-gap state in the shared admission script (one combined RPC)|0 extra|
|raw|Attach the 2d-bit segment, rounded up to bytes|0|
|none|Propagate all compatible states without a hint|1 only if undecided|
|contains|Attach one byte encoding exact A presence, use both outcomes|1 only if undecided|
|summary|Attach the 7-bit segment predicate ID in one byte|0|

See [routing, costs and ordering](ROUTING.md) before comparing methods. The state comparison measures reading a precomputed authoritative value. It excludes the cost of serializing concurrent updates. A log GET returns the missing interval, not the trusted prefix. Hints and summaries are computed by a driver with access to the gap, without using the prefix for the summary. All schemes use the same authenticated framing. Neither one bit nor seven bits implies that many bits on the wire.

## Why 67

[summary.py](summary.py) enumerates reachable score vectors, collapses all blocked vectors to one sink, and minimizes by partition refinement. There are 934 nonblocked vectors plus the sink and 56 distinct decision states. For a gap g let P(g) be the set of prefix states for which g followed by S blocks. P(empty) is the preimage of the blocked state under S. For a prepended symbol x, P(xg) is the preimage of P(g) under x. Closing these masks under all four preimages terminates with 67 masks. The edge folds the symbols **right to left** in O(d) and sends an index. The checker tests one bit of the selected mask. This implementation needs access to the buffered gap.

At lengths 0 through 8 the distinct counts are 1, 3, 10, 18, 30, 40, 50, 61, 67. Since the length-8 set is the entire closure and the length-9 set is identical, all later sets are identical. Two different masks have a distinguishing reachable prefix. Thus even for fixed d=8 a deterministic, zero-read, one-way encoder ignorant of the prefix needs at least 67 messages, or 7 fixed-width bits. This assumes arbitrary reachable prefixes and gaps. It does not imply a general bound for other policies, operations or future-state reconstruction. A single decision mask cannot replace state maintenance after the decision.

## Protocol and metrics

- Protocol v2 ignores X-Expected. Only the benchmark setup provisions the checkpoint. The edge signs policy ID, session, version, uint64 sequence, gap length, method and payload. The fixed S is implicit in the protocol. Each lab session ID names one immutable snapshot. Never reissue an ID or restore stale admission data with a live signing key. No real HTTP request body is authenticated by this simulator.
- Use [the admission guide](ADMISSION.md) for replay costs, restart behavior and integration tests. The response format changed in v2. The server and driver must use the same revision.
- A valid ambiguous certificate triggers one batched read. hold is the fraction needing that fallback among completed decisions. log/state always read so their hold is zero. store_rpc counts recovery GETs. admission_rpc counts guard calls. total_rpc sums both. Store failure or invalid input is a separate terminal HOLD counted in errors. No requests reach a real origin.
- Arrival times follow a fixed schedule. p50/p95/p99 in ms start at the planned arrival and include driver queueing, encoding, HTTP, injected delay and any GET. start_lag_p99_ms diagnoses driver saturation. sent_p50/p95/p99 in ms start when the request was actually begun, so they leave the driver's own lateness out. store_rtt_ms is the median time of one GET from the driver to the store, measured before the trials. checker_cpus and redis_cpus are average CPU cores in use during the measurement, summed over checkers, with --cpu. edge_us includes encoding and signing. resp_bytes counts recovery RESP request and reply, admission_bytes counts guard RESP traffic, http_body_bytes counts both HTTP bodies. Neither includes transport headers, HTTP headers, setup or replication. Capture interface counters separately for wire cost.
- CSV files are created exclusively. Failed, dropped and incorrect requests trigger nonzero exit after recording all rows. Quantiles cover completions only. Reject overloaded runs as latency evidence. Check client CPU and scheduled start lag. Reused HTTP connections can pin traffic to a subset of pods, so verify per-pod request distribution.
- Synthetic traces use bench.sessions and left-pad short prefixes with N to fix d. --dist browse draws 10+d i.i.d. events with probabilities .70/.20/.07/.03 then appends S. Previous blocks are sticky. Mode order is shuffled within each block. Random identifiers isolate snapshots. Workload and order depend on --seed. Fixed delays are sleeps per guard call and recovery GET, not network emulation.
- Waits for arrival times and injected delays finish by polling, because event loop timers round up to a whole millisecond. Results made before this change contain up to about 2 ms of driver lateness that differs between methods.

## Attack and failure tests

[security.py](security.py) sends attacks and failures to three checker processes over HTTP, with a real Redis server. It covers both admission modes, WINDOW 1 and 32 and every method: replay in order, at once and to another checker, changed or cut packets, a wrong key, payload and method swaps, wrong policy, version or gap length, rotated sessions, forged revocation, lost or corrupt records, Redis down and a restarted owner.

```sh
docker run --rm -p 127.0.0.1:6379:6379 redis:7.4-alpine
python security.py --store 127.0.0.1:6379
```

[The recorded run](evidence/security.csv) made 266,600 requests with no unexpected result and no wrong decision. Known limits: with local owners, old packets pass from the moment Redis marks a session as replaced until its owner confirms (2,400 of 2,400). If a Redis admission record is lost and the same ID is registered again, shared admission accepts an old packet (1,400 of 1,400). With WINDOW=1 a valid packet that arrives after a later one is refused. These tests check the protocol in this lab, not attacks on a real web application.

## Reproduction and scope

The data behind the paper is in [evidence/final](evidence/final/README.md).

The original v1 [evidence](evidence/loopback.csv) records a short loopback smoke run with Python 3.12.16 and aiohttp 3.14.5 using `python experiment.py --n 128 --rate 100 --seconds .4 --out runs/proof.csv`. It validates plumbing, not production latency. The committed Docker and GKE configurations require independent deployment validation.

The earlier [study](STUDY.md), results.json, bench.py and [1-bit ablation](ablation/README.md) use different protocols. Run `python compare.py` to regenerate the ablation CSV. The local single-principal toy HTTP demo is server.py. Use `python trace.py sample.csv` to exercise the route mapping. No private traffic, Bitcoin records or cloud credentials are included.
