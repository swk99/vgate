# Protocol v2 replay checks

Run the following from a fresh checkout with requirements.txt installed. The default in-process store is a test double. Compare modes on the same host with the same offered rate. Pick fresh output names.

```sh
python -m unittest -v
python experiment.py --replay redis --n 48 --gaps 2 8 32 64 --delay 1 --rate 100 --seconds .5 --out runs/shared.csv
python experiment.py --replay local --n 48 --gaps 2 8 32 64 --delay 1 --rate 100 --seconds .5 --out runs/local-owner.csv
```

The corresponding [shared](evidence/new-redis.csv) and [owner](evidence/new-local.csv) runs used the RESP test double. The 50 requests per condition only check behavior. Do not cite their latency as Redis or GKE results.

## Real Redis check

Use an isolated lab. After setting VGATE_KEY, LOCAL_UID and LOCAL_GID per README, run these from Bash. This integration test exercises the actual EVAL script with Redis on the Compose network.

```sh
docker compose --profile bench build
docker compose up -d --wait redis
docker compose run --rm --no-deps -e TEST_REDIS=redis:6379 --entrypoint python load -m unittest -v test_admission
for backend in redis local; do
  export REPLAY="$backend"
  docker compose up -d --wait --force-recreate checker
  docker compose run --rm --no-deps load --gaps 2 8 32 64 --delay 0 10 --out "runs/$backend.csv"
done
docker compose down
```

## Boundaries

1. Trusted setup creates random session IDs and registers (snapshot version, d, q, sequence=0) using SET NX with a 24-hour lifetime. New snapshots must use fresh IDs. Invalid signatures and malformed payloads fail before admission. Unknown IDs, expired registrations, wrong versions, incompatible lengths and equal or lower sequence numbers in default strict mode return HTTP 503 HOLD. The client increments per session across warmups, methods and trials. Forward jumps may skip **requests to evaluate the same snapshot**. They cannot update session state. Do not use this for mutable event ingestion.
2. Shared mode uses one primary Redis EVALSHA per decision, comparing and advancing the high-water mark together. Checkers load the script at startup. If Redis has lost it, the next call falls back to EVAL and reports admission_rpc=2. Sequence numbers are fixed-width big-endian strings, compared byte by byte because Lua string order follows the Redis server locale. The script returns the registered q. This adds one RPC even for summary and raw. The store must be private and trusted. Failover rollback of acknowledged writes is out of scope. After any rollback invalidate keys and sessions. See [Redis scripting semantics](https://redis.io/docs/latest/develop/programmability/eval-intro/).
3. Local mode requires one fixed checker per session (see [routing](ROUTING.md)). First use claims exclusive ownership in Redis and replaces the registration with a tombstone. Warm calls use a process-local lock and cache. A second process or restarted process cannot recover the last in-memory number and must HOLD. Reprovision a **fresh** session for further tests. This conservative design does not support migration. Local ownership ends after 12 hours, with memory retained until process exit. Run separate processes for long campaigns. The driver primes all local sessions before measurement, so the one-time RPC per ID is excluded. Never compare these warmed results to a multi-pod deployment as if guarantees were identical.
4. Keep the original score threshold. TIMEOUT_MS (default 1000, experimental) bounds admission plus recovery after body receipt. Use --timeout-ms for the embedded checker. On timeout the caller gets HOLD. An admitted sequence can be consumed even when recovery fails, so a retry needs a new sequence. Treat 503 as refusal. A successful HTTP 200 carries either decision in its binary body. Browser access and production traffic are out of scope.
5. Report recovery and admission separately. The shared guard returns q even for the state baseline. That baseline still reads the post-gap state in a separate GET. The additional fused baseline combines these in one Redis EVAL. State maintenance, session setup and local priming are excluded. The benchmark does not establish a lower bound on deployed latency.
6. Registering a new session does not revoke an old one. Use replay.rotate, or experiment.replace_session for both backends. One script marks the old ID and registers the new one, so in shared mode every old packet, including numbers never used, returns HOLD as soon as it completes. The per-decision round trips do not change. In local mode the owner decides from memory, so Redis alone does not revoke anything already claimed. The caller must also POST a signed message to /revoke on that owner. Until the owner confirms, old packets still pass. If it cannot confirm, for example because it restarted or the wrong pod answered, replace_session raises, and the new session should not be handed out. This is the cost of deciding with zero round trips. The marker lasts 24 hours, so IDs must still never be reused.
7. /revoke uses the same key as the edge, so any key holder can revoke any session. This fails closed, but a real deployment should give the control plane its own key.
