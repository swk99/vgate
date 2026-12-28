# Fused lookup, fixed owners and late evaluations

## Matched controls

With shared admission, `state` calls the admission script then GET. `fused` calls the identical script with a second key so that it validates the counter and reads the authoritative post-gap DFA state in one atomic call. It fails closed on missing state. It uses that state for S directly. Both `summary` and `fused` have total_rpc=1. The second GET inside Redis is work but not a second client round trip. Compare total_rpc, admission_bytes + resp_bytes and end-to-end latency. Precomputing and maintaining state is excluded. This lab assumes a single Redis primary, not Redis Cluster. In local mode no steady-state script call exists to fuse with, so only the original six modes run.

## Fixed direct routes

The experiment driver uses session ID modulo endpoint count on every probe, ownership claim and timed request. Each session has a single checker process. Three direct processes are supported without putting local state behind round-robin routing. The mapping is for this driver only. It cannot turn arbitrary callers of a shared Service into sticky clients.

1. Deploy using deploy/README.md with REPLAY=local and WINDOW=1 in the protected configuration. The lab Service selector is disabled for this mode. Only allow TCP 8080 from the driver to private pod IPs in a dedicated VPC-native cluster. Direct routes bypass Service source filters. Verify network policy and firewall limits first.
2. From the admin shell run `bash deploy/targets.sh` after rollout. Supply its comma-separated output unchanged as URL on the driver. Use the same targets mechanism in the Redis experiment for comparable routing. Set REPLAY and WINDOW identically on driver and servers.
3. Run `python experiment.py --replicas 3 --gaps 2 8 32 64 --delay 0 --rate 100 --out runs/direct.csv` for a smoke test. Do not change membership or URL ordering during a trial. On pod loss stop and restart with fresh session IDs. Wrong owners cannot claim a tombstoned ID. Replacing a session also needs its owner to confirm, see item 6 in [ADMISSION.md](ADMISSION.md). There is no migration. Local priming costs one Redis script call per session outside the timed interval; provisioning writes are also excluded.
4. The existing workload deliberately injects gaps. It does not establish why events would lag at a fixed owner. Use an independent edge producer and replication measurements before drawing deployment conclusions.

## Sequence policy

The default WINDOW=1 retains strict increase. WINDOW=32 is an opt-in experiment for repeated, side-effect-free evaluations of one immutable snapshot. A previously unseen sequence within [highest−31, highest] may be evaluated once. Repeated numbers, older numbers, unknown snapshots, stale versions and failed admissions HOLD. This can accept a delayed signed packet never admitted before. It is inappropriate for operations whose execution order matters. It never reorders underlying session events. The server controls admission; a different registration width fails closed. Use fresh IDs when changing configurations. The Redis variant stores 32 bytes of flags; local owners use an integer bitmap. These flags are additional memory beyond the policy summary.

## Functional evidence

With URL and STORE unset, --replicas 3 starts three distinct HTTP listeners and independent owner caches on one asyncio loop. This does not emulate three VMs. The files evidence/three-*.csv use a test RESP server, 100 offered requests per cell, and no warmup beyond local ownership priming.

```sh
for m in redis local; do
  for w in 1 32; do
    python experiment.py --n 100 --rate 200 --seconds .5 --gaps 2 8 32 64 --delay 1 --replicas 3 --window "$w" --replay "$m" --out "runs/three-$m-$w.csv"
  done
done
```

Run the TEST_REDIS command from ADMISSION.md against a disposable Redis to exercise the real Lua script. Rebuild both images before comparing versions. Do not use loopback latency for paper results.
