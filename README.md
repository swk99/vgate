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
export LOCAL_UID=$(id -u) LOCAL_GID=$(id -g)
docker compose --profile bench build
docker compose run --rm load --delay 0 5 30 --warm 1 --seconds 5 --rate 100 --out runs/docker.csv
docker compose down
```

On Windows PowerShell create the folder with `New-Item -Type Directory -Force runs` and omit the export line. Use a fresh output name per invocation. There are no published Compose ports. [GKE instructions](deploy/README.md) are separate and optional. No cloud resources are created by the local commands.

## Six methods

All methods use the same prefix checkpoint, session/version and fixed upcoming S. The edge builds the message during timed replay. Only the test harness knows the complete reference. The store is loaded with immutable, versioned records before measurement.

|CLI result|Information or action|Extra store round trips|
|---|---|---|
|log|One GET of the entire missing segment as ASCII symbols|1|
|state|Synchronous GET of the 6-bit pre-S DFA state stored in one byte|1|
|raw|Attach the 2d-bit segment, rounded up to bytes|0|
|none|Propagate all compatible states without a hint|1 only if undecided|
|contains|Attach one byte encoding exact A presence, use both outcomes|1 only if undecided|
|summary|Attach the 7-bit segment predicate ID in one byte|0|

The state comparison measures reading a precomputed authoritative value. It excludes the cost of serializing concurrent updates. A log GET returns the missing interval, not the trusted prefix. Hints and summaries are computed by a driver with access to the gap, without using the prefix for the summary. All schemes use the same authenticated framing. Neither one bit nor seven bits implies that many bits on the wire.

## Why 67

[summary.py](summary.py) enumerates reachable score vectors, collapses all blocked vectors to one sink, and minimizes by partition refinement. There are 934 nonblocked vectors plus the sink and 56 distinct decision states. For a gap g let P(g) be the set of prefix states for which g followed by S blocks. P(empty) is the preimage of the blocked state under S. For a prepended symbol x, P(xg) is the preimage of P(g) under x. Closing these masks under all four preimages terminates with 67 masks. The edge folds the symbols **right to left** in O(d) and sends an index. The checker tests one bit of the selected mask. This implementation needs access to the buffered gap.

At lengths 0 through 8 the distinct counts are 1, 3, 10, 18, 30, 40, 50, 61, 67. Since the length-8 set is the entire closure and the length-9 set is identical, all later sets are identical. Two different masks have a distinguishing reachable prefix. Thus even for fixed d=8 a deterministic, zero-read, one-way encoder ignorant of the prefix needs at least 67 messages, or 7 fixed-width bits. This assumes arbitrary reachable prefixes and gaps. It does not imply a general bound for other policies, operations or future-state reconstruction. A single decision mask cannot replace state maintenance after the decision.

## Protocol and metrics

- A trusted replay driver sets X-Expected from independent scenario metadata. It must never come from an untrusted client. The packet binds policy, snapshot, session, checkpoint, method and length to its payload with a truncated HMAC. Snapshot IDs are immutable within a run. Rotate the key and policy ID if changing the policy. Reject missing packets, wrong session/version/method, or invalid tags with HTTP 503 HOLD. The driver checks these before every run. A duplicate of the same valid snapshot is idempotent. This harness has no persistent replay ledger or production identity service.
- A valid ambiguous certificate triggers one batched read. hold is the fraction needing that fallback among completed decisions. log/state always read so their hold is zero. store_rpc counts logical GETs. Store failure or invalid input is a separate terminal HOLD counted in errors. No requests reach a real origin.
- Arrival times follow a fixed schedule. p50/p95/p99 in ms start at the planned arrival and include driver queueing, encoding, HTTP, injected delay and any GET. start_lag_p99_ms diagnoses driver saturation. edge_us includes encoding and signing. resp_bytes counts RESP request and reply, http_body_bytes counts both HTTP bodies. Neither includes transport headers, HTTP headers, setup or replication. Capture interface counters separately for wire cost.
- CSV files are created exclusively. Failed, dropped and incorrect requests trigger nonzero exit after recording all rows. Quantiles cover completions only. Reject overloaded runs as latency evidence. Check client CPU and scheduled start lag. Reused HTTP connections can pin traffic to a subset of pods, so verify per-pod request distribution.
- Synthetic traces use bench.sessions and left-pad short prefixes with N to fix d. --dist browse draws 10+d i.i.d. events with probabilities .70/.20/.07/.03 then appends S. Previous blocks are sticky. Mode order is shuffled within each block. Random identifiers isolate snapshots. Workload and order depend on --seed. Fixed delays are sleeps per GET, not network emulation.

## Reproduction and scope

[evidence](evidence) records a short loopback smoke run with Python 3.12.16 and aiohttp 3.14.5 using `python experiment.py --n 128 --rate 100 --seconds .4 --out runs/proof.csv`. It validates plumbing, not production latency. The committed Docker and GKE configurations require independent deployment validation.

The earlier [study](STUDY.md), results.json, bench.py and [1-bit ablation](ablation/README.md) use different protocols. Run `python compare.py` to regenerate the ablation CSV. The local single-principal toy HTTP demo is server.py. Use `python trace.py sample.csv` to exercise the route mapping. No private traffic, Bitcoin records or cloud credentials are included.
