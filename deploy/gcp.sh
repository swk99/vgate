#!/usr/bin/env bash
# One disposable same-zone lab on Google Cloud. Run from Cloud Shell:
#   bash deploy/gcp.sh check   show quota, creates nothing
#   bash deploy/gcp.sh up      create everything (billing starts)
#   bash deploy/gcp.sh run     shared Redis run, then local-owner run
#   bash deploy/gcp.sh status  list what still exists
#   bash deploy/gcp.sh down    delete everything (billing stops)
# up and down can be run again after a failure.
set -euo pipefail
cd "$(dirname "$0")"

LAB=vgate-lab
ZONE=${ZONE:-europe-west2-b}
REGION=${ZONE%-*}
MACHINE=${MACHINE:-n2-standard-2}      # 2 vCPUs are assumed below
NODES=3
NODE_RANGE=10.10.0.0/24
POD_RANGE=10.20.0.0/16
SERVICE_RANGE=10.30.0.0/20
RATE=${RATE:-100} SECONDS_EACH=${SECONDS_EACH:-10} WARM=${WARM:-3}
REPEAT=${REPEAT:-1} GAPS=${GAPS:-2 8 32 64} SESSIONS=${SESSIONS:-2000}

PROJECT=${PROJECT:-$(gcloud config get project 2>/dev/null || true)}
[[ -n "$PROJECT" && "$PROJECT" != "(unset)" ]] || { echo 'Select a project: gcloud config set project PROJECT_ID' >&2; exit 1; }
SA=$LAB@$PROJECT.iam.gserviceaccount.com
REPO=$REGION-docker.pkg.dev/$PROJECT/$LAB
DIR=${VGATE_DIR:-$HOME/.vgate-lab/$PROJECT}
RESULTS=${RESULTS:-$HOME/vgate-results}
export CONTEXT=gke_${PROJECT}_${ZONE}_$LAB

say() { printf '\n== %s\n' "$*"; }
gc() { gcloud --project "$PROJECT" --quiet "$@"; }
exists() { gc "$@" >/dev/null 2>&1; }
on_vm() { gc compute ssh "$1" --zone "$ZONE" --tunnel-through-iap --command "$2"; }
retry() {
  local tries=$1 i; shift
  for ((i=1; i<=tries; i++)); do
    "$@" && return
    echo "Attempt $i of $tries failed" >&2
    sleep "${RETRY_WAIT:-15}"
  done
  return 1
}

check() {
  say "Project $PROJECT, zone $ZONE, $((NODES+2)) x $MACHINE"
  gc compute regions describe "$REGION" --format=json > "$DIR/region.json"
  gc compute project-info describe --format=json > "$DIR/project.json"
  python3 - "$DIR/region.json" "$DIR/project.json" "$(((NODES+2)*2))" "$MACHINE" <<'PY'
import json,sys
region,project,need,machine=sys.argv[1:]
need=float(need)
wanted={'CPUS','CPUS_ALL_REGIONS',machine.split('-')[0].upper()+'_CPUS'}
short=False
for path in (region,project):
    for q in json.load(open(path)).get('quotas',[]):
        if q['metric'] in wanted:
            free=q['limit']-q['usage']
            short|=free<need
            print('%-18s free %5g of %5g, need %g%s'%(q['metric'],free,q['limit'],need,
                  '  TOO LOW' if free<need else ''))
if short:
    sys.exit('Not enough vCPU quota. Request more, or retry with MACHINE=e2-standard-2 if only the machine family is short.')
print('vCPU quota is sufficient')
PY
}

pull_base() {
  # Docker Hub limits anonymous pulls, so fall back to Google's mirror.
  docker pull --platform linux/amd64 "$1" || {
    docker pull --platform linux/amd64 "mirror.gcr.io/library/$1"
    docker tag "mirror.gcr.io/library/$1" "$1"
  }
}

CRANE_URL=https://github.com/google/go-containerregistry/releases/download/v0.22.1/go-containerregistry_Linux_x86_64.tar.gz
CRANE_SHA256=0ab7a1d6932a213aed964ce97666c3077fe691c8606413674a8b3e0b9ec4cda0
DAEMON_PUSH=yes

get_crane() {
  [[ -x "$DIR/crane" ]] && return
  curl -fsSL --retry 3 -o "$DIR/crane.tar.gz" "$CRANE_URL" &&
    sha256sum -c --quiet <<<"$CRANE_SHA256  $DIR/crane.tar.gz" &&
    tar -xzf "$DIR/crane.tar.gz" -C "$DIR" crane
}

push() {
  # In Cloud Shell the Docker daemon can be refused by the registry while the
  # shell itself connects, so fall back to uploading from this shell.
  local archive rc=0
  if [[ "$DAEMON_PUSH" == yes ]]; then
    retry 3 docker push "$1" && return
    echo 'Docker cannot upload. Trying again without the Docker daemon.' >&2
    DAEMON_PUSH=no
  fi
  get_crane || { echo 'Could not download the upload tool' >&2; return 1; }
  archive=$(mktemp)
  { docker save "$1" -o "$archive" && retry 5 "$DIR/crane" push "$archive" "$1"; } || rc=1
  rm -f "$archive"
  return "$rc"
}

vm() {
  exists compute instances describe "$1" --zone "$ZONE" || retry 4 gc compute instances create "$1" \
    --zone "$ZONE" --machine-type "$MACHINE" --subnet "$LAB" --no-address --tags "$1" \
    --service-account "$SA" --scopes cloud-platform \
    --image-family cos-stable --image-project cos-cloud --boot-disk-size 20GB
}

cluster() {
  exists container clusters describe "$LAB" --zone "$ZONE" || gc container clusters create "$LAB" \
    --zone "$ZONE" --machine-type "$MACHINE" --num-nodes "$NODES" --disk-type pd-standard --disk-size 30 \
    --network "$LAB" --subnetwork "$LAB" --enable-ip-alias \
    --cluster-secondary-range-name pods --services-secondary-range-name services \
    --service-account "$SA" --scopes cloud-platform
}

prepare_vm() {
  on_vm "$1" "docker-credential-gcr configure-docker --registries $REGION-docker.pkg.dev >/dev/null && mkdir -p -m 700 ~/vgate"
}

up() {
  trap 'echo "up did not finish. Resources may already cost money. Fix the cause and run up again, or run down." >&2' EXIT
  if [[ ! -f "$DIR/started" ]] && exists compute networks describe "$LAB"; then
    echo "A network named $LAB exists that this machine did not create. Check it, then run down." >&2
    exit 1
  fi
  say 'Enable APIs'
  gc services enable compute.googleapis.com container.googleapis.com artifactregistry.googleapis.com \
    iam.googleapis.com iap.googleapis.com
  if [[ ! -f "$DIR/started" ]]; then
    check
  fi
  touch "$DIR/started"

  say 'Network and firewall'
  exists compute networks describe "$LAB" || gc compute networks create "$LAB" --subnet-mode custom
  exists compute networks subnets describe "$LAB" --region "$REGION" || gc compute networks subnets create "$LAB" \
    --network "$LAB" --region "$REGION" --range "$NODE_RANGE" \
    --secondary-range "pods=$POD_RANGE,services=$SERVICE_RANGE" --enable-private-ip-google-access
  # 35.235.240.0/20 is Google's IAP range. Nothing is open to the internet.
  exists compute firewall-rules describe "$LAB-ssh" || gc compute firewall-rules create "$LAB-ssh" \
    --network "$LAB" --allow tcp:22 --source-ranges 35.235.240.0/20 --target-tags "$LAB-redis,$LAB-driver"
  exists compute firewall-rules describe "$LAB-redis" || gc compute firewall-rules create "$LAB-redis" \
    --network "$LAB" --allow tcp:6379 --source-ranges "$NODE_RANGE,$POD_RANGE" --target-tags "$LAB-redis"
  exists compute firewall-rules describe "$LAB-checker" || gc compute firewall-rules create "$LAB-checker" \
    --network "$LAB" --allow tcp:8080 --source-tags "$LAB-driver"

  say 'Registry and service account'
  exists artifacts repositories describe "$LAB" --location "$REGION" || gc artifacts repositories create "$LAB" \
    --location "$REGION" --repository-format docker
  exists iam service-accounts describe "$SA" || gc iam service-accounts create "$LAB"
  # New accounts take a moment to become visible to IAM.
  retry 6 gc projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$SA" \
    --role roles/container.defaultNodeServiceAccount --condition None >/dev/null
  retry 6 gc artifacts repositories add-iam-policy-binding "$LAB" --location "$REGION" \
    --member "serviceAccount:$SA" --role roles/artifactregistry.reader >/dev/null

  say 'Images'
  local image
  image=$REPO/vgate:$(git -C .. rev-parse --short HEAD)
  if [[ -n "$(git -C .. status --porcelain --untracked-files=no)" ]]; then
    image+=-modified
  fi
  gc auth configure-docker "$REGION-docker.pkg.dev"
  pull_base python:3.12-slim
  pull_base redis:7.4-alpine
  docker build --platform linux/amd64 -t "$image" ..
  docker tag redis:7.4-alpine "$REPO/redis:7.4-alpine"
  push "$image"
  push "$REPO/redis:7.4-alpine"
  echo "$image" > "$DIR/image"

  say 'Two VMs'
  vm "$LAB-redis"
  vm "$LAB-driver"
  say 'Cluster (several minutes)'
  cluster
  gc container clusters get-credentials "$LAB" --zone "$ZONE"

  say 'Redis'
  if [[ ! -f "$DIR/secrets" ]]; then
    printf 'VGATE_KEY=%s\nREDIS_PASSWORD=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > "$DIR/secrets"
  fi
  retry 8 prepare_vm "$LAB-redis"
  retry 8 prepare_vm "$LAB-driver"
  # Secrets travel over SSH stdin, never through arguments, metadata or Git.
  sed -n 's/^REDIS_PASSWORD=/requirepass /p' "$DIR/secrets" | { cat; printf 'save ""\nappendonly no\n'; } |
    on_vm "$LAB-redis" 'umask 077; cat > ~/vgate/redis.conf'
  on_vm "$LAB-redis" "sudo -E docker rm -f vgate-redis >/dev/null 2>&1; sudo -E docker run -d --restart unless-stopped \
    --name vgate-redis --user \$(id -u):\$(id -g) -p 6379:6379 -v ~/vgate/redis.conf:/etc/redis-lab.conf:ro \
    $REPO/redis:7.4-alpine redis-server /etc/redis-lab.conf"
  touch "$DIR/ready"
  trap - EXIT
  say 'Ready. Billing is running. Next: bash deploy/gcp.sh run'
}

internal_ip() {
  gc compute instances describe "$1" --zone "$ZONE" --format 'value(networkInterfaces[0].networkIP)'
}

run_one() {
  local backend=$1 image urls name state rc
  image=$(cat "$DIR/image")
  say "Deploy checkers with REPLAY=$backend"
  { cat "$DIR/secrets"; printf 'STORE=%s:6379\nREPLAY=%s\nWINDOW=1\n' "$(internal_ip "$LAB-redis")" "$backend"; } > "$DIR/vgate.env"
  DIRECT_ONLY=1 IMAGE=$image CONFIG=$DIR/vgate.env LOAD_IP=$(internal_ip "$LAB-driver") bash apply.sh
  # Old pods can linger for a few seconds after a rollout.
  retry 8 bash targets.sh > "$DIR/targets"
  urls=$(tail -n 1 "$DIR/targets")
  { cat "$DIR/vgate.env"; echo "URL=$urls"; } | on_vm "$LAB-driver" 'umask 077; cat > ~/vgate/env'

  name=$(date -u +%Y%m%d-%H%M%S)-$backend
  say "Measure $name"
  on_vm "$LAB-driver" "sudo -E docker rm -f vgate-run >/dev/null 2>&1; mkdir -p ~/vgate/runs && \
    sudo -E docker run -d --name vgate-run --network host --user \$(id -u):\$(id -g) \
    --env-file ~/vgate/env -v ~/vgate/runs:/app/runs --entrypoint python $image experiment.py \
    --site same-zone --replicas $NODES --delay 0 --gaps $GAPS --rate $RATE --n $SESSIONS \
    --warm $WARM --seconds $SECONDS_EACH --repeat $REPEAT --out runs/$name.csv"
  # Poll in short connections, so a dropped Cloud Shell tab does not stop the run.
  while true; do
    sleep "${POLL_WAIT:-20}"
    state=$(on_vm "$LAB-driver" "sudo docker inspect -f '{{.State.Running}} {{.State.ExitCode}}' vgate-run; \
      echo cells \$(tail -n +2 ~/vgate/runs/$name.csv 2>/dev/null | wc -l)" 2>/dev/null) || continue
    printf '\r%s ' "$(tr '\n' ' ' <<<"$state")"
    [[ "$state" == true* ]] || break
  done
  echo
  rc=$(awk 'NR==1{print $2}' <<<"$state")
  mkdir -p "$RESULTS"
  on_vm "$LAB-driver" "cat ~/vgate/runs/$name.csv" > "$RESULTS/$name.csv" 2>/dev/null || true
  [[ -s "$RESULTS/$name.csv" ]] || rm -f "$RESULTS/$name.csv"
  if [[ "$rc" != 0 ]]; then
    on_vm "$LAB-driver" 'sudo docker logs --tail 15 vgate-run 2>&1' >&2 || true
    echo "The $backend run failed with exit code $rc. Lab is still running and costing money." >&2
    return 1
  fi
  report "$RESULTS/$name.csv"
}

report() {
  python3 - "$1" <<'PY'
import csv,sys
rows=list(csv.DictReader(open(sys.argv[1])))
if not rows:
    sys.exit('No measurements were written')
print('%4s %-9s %8s %8s %8s %6s %6s'%('d','method','p50 ms','p99 ms','lag p99','RPCs','n'))
for r in sorted(rows,key=lambda r:(int(r['d']),r['mode'])):
    if r['p50_ms']:
        print('%4s %-9s %8.2f %8.2f %8.2f %6.2f %6s'%(r['d'],r['mode'],float(r['p50_ms']),
              float(r['p99_ms']),float(r['start_lag_p99_ms']),float(r['total_rpc']),r['completed']))
print('errors %d, dropped %d, mismatches %d'%tuple(sum(int(r[k]) for r in rows) for k in ('errors','dropped','mismatches')))
print('Saved',sys.argv[1])
PY
}

run() {
  [[ -f "$DIR/ready" ]] || { echo 'Run up first' >&2; exit 1; }
  local backend
  for backend in ${1:-redis local}; do
    [[ "$backend" == redis || "$backend" == local ]] || { echo 'Use: run [redis|local]' >&2; exit 1; }
    run_one "$backend"
  done
  say 'Done. Delete the lab when finished: bash deploy/gcp.sh down'
}

list() {
  # A list that cannot be read must not look like an empty one.
  local label=$1 out; shift
  out=$(gc "$@") || { echo "Could not list: $label" >&2; return 1; }
  if [[ -n "$out" ]]; then
    printf '%s: %s\n' "$label" "$(tr '\n' ' ' <<<"$out")"
  fi
}

leftovers() {
  list cluster container clusters list --filter "name=$LAB" --format 'value(name)' &&
  list VM compute instances list --filter "networkInterfaces.network~/$LAB\$" --format 'value(name)' &&
  list disk compute disks list --filter "name~$LAB" --format 'value(name)' &&
  list 'forwarding rule' compute forwarding-rules list --filter "network~/$LAB\$" --format 'value(name)' &&
  list registry artifacts repositories list --location "$REGION" --filter "name~/$LAB\$" --format 'value(name)' &&
  list network compute networks list --filter "name=$LAB" --format 'value(name)' &&
  list 'service account' iam service-accounts list --filter "email=$SA" --format 'value(email)'
}

status() {
  local found
  found=$(leftovers) || { echo 'Could not check everything. Look at the Cloud console.' >&2; return 1; }
  if [[ -n "$found" ]]; then
    printf 'Still exists in %s:\n%s\n' "$PROJECT" "$found"
    return 1
  fi
  echo "Nothing named $LAB is left in $PROJECT"
}

gone() {
  # Delete if present. Failures are collected by the final status check.
  local kind=$1; shift
  echo "Deleting $kind"
  "$@" || echo "Could not delete $kind yet" >&2
}

down() {
  local answer rule
  echo "This deletes the cluster, VMs, network, registry and service account named $LAB in $PROJECT."
  echo "Results in $RESULTS are kept."
  read -r -p "Type the project ID to continue: " answer
  [[ "$answer" == "$PROJECT" ]] || { echo 'Cancelled'; exit 1; }
  if exists container clusters describe "$LAB" --zone "$ZONE"; then
    gone cluster gc container clusters delete "$LAB" --zone "$ZONE" &
  fi
  for vm_name in "$LAB-redis" "$LAB-driver"; do
    if exists compute instances describe "$vm_name" --zone "$ZONE"; then
      gone "$vm_name" gc compute instances delete "$vm_name" --zone "$ZONE" &
    fi
  done
  wait
  if exists artifacts repositories describe "$LAB" --location "$REGION"; then
    gone registry gc artifacts repositories delete "$LAB" --location "$REGION"
  fi
  if exists iam service-accounts describe "$SA"; then
    gone 'role binding' gc projects remove-iam-policy-binding "$PROJECT" --member "serviceAccount:$SA" \
      --role roles/container.defaultNodeServiceAccount --condition None >/dev/null
    gone 'service account' gc iam service-accounts delete "$SA"
  fi
  # The network is dedicated to this lab, so every rule on it goes too.
  for rule in $(gc compute firewall-rules list --filter "network~/$LAB\$" --format 'value(name)'); do
    gone "firewall rule $rule" gc compute firewall-rules delete "$rule"
  done
  if exists compute networks subnets describe "$LAB" --region "$REGION"; then
    gone subnet gc compute networks subnets delete "$LAB" --region "$REGION"
  fi
  if exists compute networks describe "$LAB"; then
    gone network gc compute networks delete "$LAB"
  fi
  say 'Check'
  if status; then
    rm -rf "$DIR"
  else
    echo 'Some resources remain. Wait a minute and run down again.' >&2
    exit 1
  fi
}

umask 077
mkdir -p "$DIR"
case "${1:-}" in
  check|up|status|down) "$1" ;;
  run) run "${2:-}" ;;
  *) sed -n '2,8p' "$(basename "$0")"; exit 1 ;;
esac
