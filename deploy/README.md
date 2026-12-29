# Optional London experiment

These commands incur charges. Run manually in a dedicated test project. Use an isolated VPC with private addressing, controlled egress, GKE-compatible subnet ranges, an existing Artifact Registry repository and node pull permission. Keep secrets outside Git. No public endpoint is needed.

## Scripted lab

[gcp.sh](gcp.sh) creates, runs and deletes everything in one zone. Use a project that has billing enabled and nothing important in it. In [Cloud Shell](https://shell.cloud.google.com):

```sh
git clone https://github.com/swk99/vgate.git && cd vgate
gcloud config set project PROJECT_ID
ZONE=europe-west1-b bash deploy/gcp.sh all && bash deploy/gcp.sh down PROJECT_ID
```

`all` creates the lab, runs the final measurements and downloads them. `down` then deletes the lab. If anything stops in between, use the same line again. It rejoins or continues the measurements, and does not repeat a campaign that is already downloaded.

- Cloud Shell stops after 40 minutes without input. The measurements run on the driver VM and do not need it, but **the lab keeps costing money until `down` has run**.
- `up` creates a dedicated VPC, three GKE nodes, a Redis VM, a driver VM, a registry and a service account. The zone is remembered until `down`. `check` compares vCPU, VM and address quotas and creates nothing. Free trial accounts cannot raise quotas.
- `run quick` is a short check of behavior. `run final` is the campaign below. Both deploy one set of three checkers for each admission mode. Only one set receives requests at a time.
- Results go to `~/vgate-results`: one CSV for each run, and a folder with its parts, log, schedule and machine settings. `cloudshell download FILE` saves one to your computer.
- `down` saves results that are still on the driver, deletes everything named vgate-lab in every region and lists what remains. Check that it ends with "Nothing named vgate-lab is left". `status` repeats that check.
- The VMs have no external address. SSH goes through IAP. Redis accepts only the node and pod ranges, and checkers accept the driver. No load balancer is created.

### Final campaign

728 measurements, about 4 hours. Seven methods with shared admission, six with local owners. WINDOW is 1.

| Part | Conditions | Requests per second | Timed and warm-up seconds | Repeats | Checkers |
|---|---|---:|---:|---:|---:|
| latency | d = 2, 8, 32, 64 | 200 | 20 + 3 | 5 | 3 |
| delay | d = 8, injected Redis delay 5, 10, 30 ms | 200 | 20 + 3 | 5 | 3 |
| load | d = 8 | 1000, 2000, 3000, 4000, 5000, 6000, 8000 | 8 + 2 | 3 | 1 |

- Repeats use seeds 42 to 46 and are spread over the whole run. The order of methods is shuffled and the first admission mode alternates.
- The delay part waits in the checker before each Redis call. It is injected delay, not a measured network.
- The load part sends to one checker, limited to one CPU, through a [lighter HTTP client](../client.py). Past the limit, requests beyond 512 in flight are dropped and counted. Read the driver lag column before using a rate as evidence.
- A step is one part, repeat and admission mode. An interrupted step starts again. Finished steps are kept.

The rest of this guide describes the manual setup and the larger experiments.

## Layout

- GKE Standard zonal europe-west2-b, three n2-standard-2 nodes and one checker per node. Disable autoscaling for measurements. An internal TCP load balancer admits only the driver private IP. See [GKE internal load balancing](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/internal-load-balancing).
- One n2-standard-2 driver VM in europe-west2-b with Python 3.12 and this checkout. One disposable n2-standard-2 Redis VM per active site. Compare europe-west2-b, europe-west2-c and europe-west1-b sequentially. The 10 vCPU layout assumes one active store. Check regional, project-wide, IP and upgrade surge quotas separately. Keep the driver in London.
- Use private IPs on the same VPC. Restrict TCP 6379 at the VPC firewall to the driver, checker pod/node ranges and optional replication peer. RESP and HTTP use plaintext for synthetic lab traffic only. Do not expose the service to public clients.

## Build and deploy

Example from the repository root with authenticated gcloud, Docker and kubectl. Select your own project and registry. The cluster creation step is optional for an existing compatible cluster.

```sh
export IMAGE=europe-west2-docker.pkg.dev/PROJECT/REPOSITORY/vgate:RUN_ID
gcloud auth configure-docker europe-west2-docker.pkg.dev
docker buildx build --platform linux/amd64 -t "$IMAGE" --push .
gcloud container clusters create vgate-lab --zone europe-west2-b --machine-type n2-standard-2 --num-nodes 3 --enable-ip-alias --network "$NETWORK" --subnetwork "$SUBNET"
gcloud container clusters get-credentials vgate-lab --zone europe-west2-b
export CONTEXT=$(kubectl config current-context)
```

Create a protected file outside this repository, mode 600, with three unquoted entries. Generate each secret separately with `openssl rand -hex 32`. Substitute all placeholders before deploying.

```text
STORE=PRIVATE_REDIS_IP:6379
VGATE_KEY=SHARED_RANDOM_SECRET
REDIS_PASSWORD=OTHER_RANDOM_SECRET
```

On the dedicated Redis VM export PRIVATE_IP and REDIS_PASSWORD through a secure channel and run `bash deploy/redis.sh`. Docker must be available to the current user. The script starts a single disposable primary. On the deployment machine:

```sh
export CONFIG="$HOME/vgate.env" LOAD_IP=PRIVATE_DRIVER_IP
bash deploy/apply.sh
kubectl --context "$CONTEXT" -n vgate-lab get svc vgate
```

Wait for a private forwarding IP. Update STORE and rerun apply.sh for each placement. On the driver install requirements.txt and export the same three variables from the trusted environment file. Set URL to http://PRIVATE_FORWARDING_IP:8080. Never send the environment file with results.

## Schedule

First sweep fixed rates for each placement and both d values. Adjust the range until throughput flattens or drops, queues or latency rise persistently. Recheck the knee with longer trials. Use the lowest sustainable rate across the compared conditions as the shared capacity, then set HALF to 50% of that number. Do not use the example rates as capacity estimates.

```sh
python experiment.py --delay 0 --rate 50 100 200 400 --seconds 10 --warm 3 --site "$SITE" --replicas 3 --out "runs/pilot-$SITE.csv"
python experiment.py --delay 0 --gaps 2 8 --rate "$HALF" --warm 60 --seconds 180 --repeat 5 --site "$SITE" --replicas 3 --out "runs/main-$SITE.csv"
```

Set SITE to same-zone, cross-zone or cross-region. With seven shared methods each main invocation covers 70 trials. Three placements total 210 trials and 14 hours before setup, drain and calibration. For the optional scaling check use one placement at d=8, scale with `kubectl -n vgate-lab scale deployment/vgate --replicas=1` then 3, wait for readiness and run with --replicas matching the actual count and --rate followed by the two rates for 50% and 80%. For a shared single load balancer the replicas flag records metadata only.

## Measuring observed lag

Controlled d is not measured replication delay. Separately provision a dedicated asynchronous Redis replica using the same lab password and primary authentication. Check its replication link before sampling. From the driver:

```sh
python probe.py PRIMARY_IP:6379 REPLICA_IP:6379 100 60 > lag.csv
```

This samples a monotonically increasing marker and compares replica visibility to the latest acknowledged write before each read. It is a lower estimate of outstanding records, affected by remote read time and serial writer throughput. Record actual achieved updates. This separate probe does not measure per-user HTTP gaps or prove that real deployments exhibit d=8.

Remove the lab service and deployment when finished, wait for the forwarding rule to be released, and remove any dedicated cluster, test VMs, disks and registry artifacts you created. Verify billing resources independently.

## Replay admission v2

Use REPLAY=redis for shared admission (default). For three local owners see [direct routing](../ROUTING.md). Use a fresh random VGATE_KEY shared by checker and driver. All pods must access the same authoritative Redis primary. Run the local-owner comparison on one process using [ADMISSION.md](../ADMISSION.md). TIMEOUT_MS may be included in the protected file. For the extended sweep add --gaps 2 8 32 64 in place of --gaps 2 8 and split the schedule by site. This doubles the main trial count.
