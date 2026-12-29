#!/usr/bin/env bash
# One disposable lab on Google Cloud. Run from Cloud Shell:
#   bash deploy/gcp.sh all               up, then the final measurements, resumable
#   bash deploy/gcp.sh check             show quota, creates nothing
#   bash deploy/gcp.sh up                create everything (billing starts)
#   bash deploy/gcp.sh run [quick|final] measure on the driver VM, or rejoin a run
#   bash deploy/gcp.sh status            list what still exists
#   bash deploy/gcp.sh down [PROJECT_ID] delete everything (billing stops)
# Each command can be repeated after a failure. The zone is remembered until down.
set -euo pipefail
cd "$(dirname "$0")"

LAB=vgate-lab
MACHINE=${MACHINE:-n2-standard-2}      # 2 vCPUs are assumed below
NODES=3
NODE_RANGE=10.10.0.0/24
POD_RANGE=10.20.0.0/16
SERVICE_RANGE=10.30.0.0/20
PROJECT=${PROJECT:-$(gcloud config get project 2>/dev/null || true)}
[[ -n "$PROJECT" && "$PROJECT" != "(unset)" ]] || { echo 'Select a project: gcloud config set project PROJECT_ID' >&2; exit 1; }
SA=$LAB@$PROJECT.iam.gserviceaccount.com
DIR=${VGATE_DIR:-$HOME/.vgate-lab/$PROJECT}
RESULTS=${RESULTS:-$HOME/vgate-results}

load_zone() {
  local saved=''
  if [[ -f "$DIR/zone" ]]; then
    saved=$(cat "$DIR/zone")
  elif [[ -f "$DIR/started" ]]; then
    # Made by an older version of this script, which did not save the zone.
    saved=$(gc compute instances list --filter "name=$LAB-driver" --format 'value(zone.basename())')
  fi
  if [[ -n "$saved" && "${ZONE:-$saved}" != "$saved" ]]; then
    echo "The current lab is in $saved. Unset ZONE, or run down first to move it." >&2
    exit 1
  fi
  ZONE=${ZONE:-${saved:-europe-west2-b}}
  REGION=${ZONE%-*}
  REPO=$REGION-docker.pkg.dev/$PROJECT/$LAB
  export CONTEXT=gke_${PROJECT}_${ZONE}_$LAB
}

say() { printf '\n== %s\n' "$*"; }
# Nothing here may read stdin, or it would swallow commands pasted after it.
gc() { gcloud --project "$PROJECT" --quiet "$@" </dev/null; }
exists() { gc "$@" >/dev/null 2>&1; }
on_vm() { gc compute ssh "$1" --zone "$ZONE" --tunnel-through-iap --command "$2"; }
send_vm() { gcloud --project "$PROJECT" --quiet compute ssh "$1" --zone "$ZONE" --tunnel-through-iap --command "$2"; }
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
  python3 - "$DIR/region.json" "$DIR/project.json" "$NODES" "$MACHINE" <<'PY'
import json,sys
region,project,nodes,machine=sys.argv[1:]
nodes=int(nodes)
vms=nodes+2
cpus=vms*2
need={'CPUS':cpus,'CPUS_ALL_REGIONS':cpus,machine.split('-')[0].upper()+'_CPUS':cpus,
      'INSTANCES':vms,'IN_USE_ADDRESSES':nodes}
short=False
for path in (region,project):
    for q in json.load(open(path)).get('quotas',[]):
        if q['metric'] in need:
            free=q['limit']-q['usage']
            low=free<need[q['metric']]
            short|=low
            print('%-18s free %5g of %5g, need %g%s'%(q['metric'],free,q['limit'],need[q['metric']],
                  '  TOO LOW' if low else ''))
if short:
    sys.exit('Not enough quota. A lab that is still running also counts as used. '
             'Otherwise try a zone in another region, for example ZONE=europe-west1-b.')
print('Quota is sufficient')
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
  if [[ -f "$DIR/ready" && "$(run_state || true)" == running* ]]; then
    echo 'Measurements are running. up would restart Redis under them. Use run to rejoin.' >&2
    exit 1
  fi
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
  echo "$ZONE" > "$DIR/zone"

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
    send_vm "$LAB-redis" 'umask 077; cat > ~/vgate/redis.conf'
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

deploy_checkers() {
  # One checker set per admission mode. Only one set gets traffic at a time, so
  # the whole schedule can run on the driver without this shell.
  local backend=$1 env=$DIR/vgate.env driver
  say "Deploy checkers with REPLAY=$backend"
  { cat "$DIR/secrets"; printf 'STORE=%s:6379\nREPLAY=%s\nWINDOW=1\n' "$(internal_ip "$LAB-redis")" "$backend"; } > "$env"
  driver=$(internal_ip "$LAB-driver")
  export CHECKER=vgate-$backend
  DIRECT_ONLY=1 CPU_REQUEST=250m IMAGE=$(cat "$DIR/image") CONFIG=$env LOAD_IP=$driver bash apply.sh
  # Old pods can linger for a few seconds after a rollout.
  retry 8 bash targets.sh > "$DIR/targets"
  { cat "$env"; echo "URL=$(tail -n 1 "$DIR/targets")"; } |
    send_vm "$LAB-driver" "umask 077; mkdir -p ~/vgate/plan; cat > ~/vgate/plan/$backend.env"
}

plan() {
  # Prints the schedule that runs inside the driver container. Finished steps
  # are kept, so starting it again continues where it stopped.
  cat <<'EOF'
cd /app
step() {
  part=$1 rep=$2 set=$3 cells=$4; shift 4
  out=runs/$name/$part-$rep-$set
  [ ! -f "$out.csv" ] || return 0
  rm -f "$out.tmp"
  echo "== $part, repeat $rep, $set"
  (
    set -a; . "/plan/$set.env"; set +a
    replicas=3
    # The load sweep finds the limit of one checker.
    [ "$part" != load ] || { URL=${URL%%,*}; replicas=1; }
    python experiment.py --site same-zone --replicas "$replicas" --seed "$((41+rep))" --cpu --out "$out.tmp" "$@"
  )
  if [ "$(grep -vc '^mode,' "$out.tmp" 2>/dev/null)" = "$cells" ]; then
    mv "$out.tmp" "$out.csv"
  else
    echo "$part-$rep-$set stopped early" >> "runs/$name/failed"
    missing=1
  fi
}
each() {
  # Alternate which set goes first, so slow drift does not favor either.
  part=$1 reps=$2 per=$3; shift 3
  [ "$rep" -le "$reps" ] || return 0
  if [ "$((rep%2))" = 1 ]; then order='redis local'; else order='local redis'; fi
  for backend in $order; do
    if [ "$backend" = redis ]; then cells=$((7*per)); else cells=$((6*per)); fi
    step "$part" "$rep" "$backend" "$cells" "$@"
  done
}
EOF
  echo "name=$2"
  if [[ "$1" == quick ]]; then
    TOTAL=52 MINUTES=13
    cat <<'EOF'
schedule() { each latency 1 4 --delay 0 --gaps 2 8 32 64 --rate 100 --warm 3 --seconds 10 --n 2000; }
EOF
  else
    # Rows: 13 methods x (4 gaps x 5 + 3 delays x 5 + 7 rates x 3).
    TOTAL=728 MINUTES=235
    cat <<'EOF'
schedule() {
  each latency 5 4 --delay 0 --gaps 2 8 32 64 --rate 200 --warm 3 --seconds 20 --n 2000
  each delay 5 3 --delay 5 10 30 --gaps 8 --rate 200 --warm 3 --seconds 20 --n 2000
  each load 3 7 --delay 0 --gaps 8 --rate 1000 2000 3000 4000 5000 6000 8000 --warm 2 --seconds 8 --n 8000 --client raw
}
EOF
  fi
  cat <<'EOF'
for pass in 1 2 3; do
  missing=0
  for rep in 1 2 3 4 5; do schedule; done
  [ "$missing" = 1 ] || { touch "runs/$name/done"; exit 0; }
  sleep 10
done
exit 1
EOF
}

# shellcheck disable=SC2016
run_state() {
  # Prints: none, or: STATUS CELLS NAME TOTAL
  on_vm "$LAB-driver" 'cd ~/vgate 2>/dev/null && [ -f current ] || { echo none; exit 0; }
    read -r name total < current
    status=$(sudo docker inspect -f "{{.State.Status}}" vgate-run 2>/dev/null) || status=missing
    [ ! -f "runs/$name/done" ] || status=finished
    cells=$(cat runs/$name/*.csv runs/$name/*.tmp 2>/dev/null | grep -vc ^mode,)
    echo "$status $cells $name $total"' 2>/dev/null
}

launch() {
  # Checkers are deployed again even for a resumed run, since addresses may have changed.
  local backend
  # Remove the single set that older versions of this script used.
  kubectl --context "$CONTEXT" -n vgate-lab delete deployment vgate --ignore-not-found
  for backend in redis local; do
    deploy_checkers "$backend"
  done
  on_vm "$LAB-driver" "sudo -E docker rm -f vgate-run >/dev/null 2>&1; \
    sudo -E docker run -d --name vgate-run --network host --user \$(id -u):\$(id -g) \
    -v ~/vgate/plan:/plan:ro -v ~/vgate/runs:/app/runs --entrypoint sh $(cat "$DIR/image") /plan/plan.sh"
}

start_run() {
  local name TOTAL MINUTES
  name=$(date -u +%Y%m%d-%H%M%S)-$1
  plan "$1" "$name" > "$DIR/plan.sh"
  say "$TOTAL measurements, about $((MINUTES/60)) h $((MINUTES%60)) min"
  send_vm "$LAB-driver" "umask 077; mkdir -p ~/vgate/plan ~/vgate/runs/$name && cat > ~/vgate/plan/plan.sh && \
    cp ~/vgate/plan/plan.sh ~/vgate/runs/$name/ && echo $name $TOTAL > ~/vgate/current" < "$DIR/plan.sh"
  launch
}

settings() {
  echo "image $(cat "$DIR/image")"
  echo "zone $ZONE"
  echo "driver $(gc compute instances describe "$LAB-driver" --zone "$ZONE" --format 'value(machineType.basename(),cpuPlatform)')"
  echo "redis $(gc compute instances describe "$LAB-redis" --zone "$ZONE" --format 'value(machineType.basename(),cpuPlatform)')"
  echo "gke $(gc container clusters describe "$LAB" --zone "$ZONE" --format 'value(currentMasterVersion,currentNodeCount,nodeConfig.machineType)')"
}

collect() {
  # Copy results here before the driver forgets the run. Every step is chained,
  # because callers may run this where set -e is off.
  mkdir -p "$RESULTS/$1" &&
  on_vm "$LAB-driver" "sudo docker logs vgate-run > ~/vgate/runs/$1/log.txt 2>&1; tar -C ~/vgate/runs/$1 -cf - ." > "$DIR/results.tar" &&
  tar -xf "$DIR/results.tar" -C "$RESULTS/$1" &&
  rm -f "$DIR/results.tar" &&
  settings > "$RESULTS/$1/settings.txt" &&
  report "$RESULTS/$1" "$2"
}

report() {
  python3 - "$1" "$2" <<'PY'
import csv,glob,os,statistics as st,sys
from collections import defaultdict
folder,total=sys.argv[1],int(sys.argv[2])
rows=[]
for path in sorted(glob.glob(folder+'/*.csv')):
    part,rep,_=os.path.basename(path).split('-',2)
    for r in csv.DictReader(open(path)):
        rows.append(dict(r,repeat=rep,part=part))
if rows:
    with open(folder+'.csv','w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0],lineterminator='\n'); w.writeheader(); w.writerows(rows)
groups=defaultdict(list)
for r in rows:
    if r['p50_ms']:
        groups[r['part'],r['replay'],float(r['delay_ms']),int(r['d']),r['mode'],float(r['rate'])].append(r)
col=lambda g,k:[float(r[k]) for r in g]
last=None
for (part,replay,delay,d,mode,_),g in sorted(groups.items()):
    if part=='load':
        continue
    if (part,replay)!=last:
        last=part,replay
        print('\n%s, %s admission'%('Latency' if part=='latency' else 'Injected Redis delay',replay))
        print('%5s %4s %-9s %8s %17s %8s %8s %8s %6s %7s'%('delay','d','method','p50 ms','p50 min-max','p95 ms','p99 ms','lag p99','RPCs','n'))
    p50=col(g,'p50_ms')
    print('%5g %4d %-9s %8.2f %8.2f-%8.2f %8.2f %8.2f %8.2f %6.2f %7d'%(delay,d,mode,st.median(p50),min(p50),max(p50),
          st.median(col(g,'p95_ms')),st.median(col(g,'p99_ms')),st.median(col(g,'start_lag_p99_ms')),
          st.mean(col(g,'total_rpc')),sum(int(r['completed']) for r in g)))
rates=sorted({k[5] for k in groups if k[0]=='load'})
for replay in ('redis','local'):
    modes=sorted({k[4] for k in groups if k[:2]==('load',replay)})
    if modes:
        print('\nLoad on one checker, %s admission: completed per second, p99 ms, driver lag p99 ms'%replay)
        print('%-9s'%'offered'+''.join('%20g'%r for r in rates))
    for mode in modes:
        line='%-9s'%mode
        for rate in rates:
            g=groups.get(('load',replay,0.0,8,mode,rate))
            line+='%20s'%('%.0f %.1f %.1f'%tuple(st.median(col(g,k)) for k in ('achieved_rps','p99_ms','start_lag_p99_ms')) if g else '-')
        print(line)
bad=lambda keep,k:sum(int(r[k]) for r in rows if keep==(r['part']=='load'))
print('\n%d of %d measurements. mismatches %d'%(len(rows),total,bad(True,'mismatches')+bad(False,'mismatches')))
print('Outside the load sweep: errors %d, dropped %d. In the sweep, past the limit: errors %d, dropped %d'%(
      bad(False,'errors'),bad(False,'dropped'),bad(True,'errors'),bad(True,'dropped')))
print('Values are medians over repeats. n is the total number of requests.')
print('Saved',folder+'.csv' if rows else folder)
PY
}

run() {
  local preset=${1:-quick} state status cells name total failures=0
  [[ "$preset" == quick || "$preset" == final ]] || { echo 'Use: run [quick|final]' >&2; exit 1; }
  [[ -f "$DIR/ready" ]] || { echo 'Run up first' >&2; exit 1; }
  state=$(retry 3 run_state) || { echo 'Cannot reach the driver VM' >&2; exit 1; }
  case "$state" in
    none) start_run "$preset" ;;
    running*|finished*) echo 'Rejoining the run that was already started.' ;;
    *) echo "The earlier run stopped ($state). Continuing it, finished steps are kept."; launch ;;
  esac
  echo 'The measurements continue on the driver VM if this window closes. Use the same command to rejoin.'
  # Poll in short connections.
  while true; do
    if state=$(run_state) && read -r status cells name total <<<"$state" && [[ -n "${total:-}" ]]; then
      failures=0
      printf '\r%s, %s of %s measurements ' "$status" "$cells" "$total"
      [[ "$status" == running ]] || break
    else
      failures=$((failures+1))
      if ((failures>=10)); then
        echo 'Lost contact with the driver VM. The run may still be going. Try the same command again.' >&2
        exit 1
      fi
    fi
    sleep "${POLL_WAIT:-20}"
  done
  echo
  collect "$name" "$total"
  if [[ "$status" != finished ]]; then
    echo "The run stopped early. Use the same command to continue it. Details: $RESULTS/$name/log.txt" >&2
    exit 1
  fi
  on_vm "$LAB-driver" 'rm -f ~/vgate/current'
  if [[ "$name" == *-final ]]; then
    echo "$name" > "$RESULTS/final-finished"
  fi
  say "Billing is still running. Delete the lab when finished: bash deploy/gcp.sh down $PROJECT"
}

all() {
  if [[ -f "$RESULTS/final-finished" ]]; then
    echo "Already finished: $RESULTS/$(cat "$RESULTS/final-finished").csv"
    echo "To measure again, delete $RESULTS/final-finished first."
    return
  fi
  if [[ ! -f "$DIR/ready" ]] || [[ "$(retry 3 run_state)" == none ]]; then
    up
  fi
  run final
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
  list registry artifacts repositories list --location all --filter "name~/$LAB\$" --format 'value(name)' &&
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

confirm() {
  local answer
  echo "This deletes the cluster, VMs, networks, registry and service account named $LAB in $PROJECT."
  echo "Results in $RESULTS are kept."
  if [[ -n "${1:-}" ]]; then
    [[ "$1" == "$PROJECT" ]] && return
    echo "$1 is not the selected project. Nothing was deleted." >&2
    exit 1
  fi
  # Lines pasted after the command land here too, so a wrong answer asks again.
  for _ in 1 2 3 4 5; do
    read -r -p "Type the project ID ($PROJECT) to continue: " answer || break
    [[ "$answer" == "$PROJECT" ]] && return
    echo 'That does not match. Nothing was deleted.'
  done
  echo 'Cancelled'
  exit 1
}

save_results() {
  # Results that exist only on the driver would be deleted with it.
  local state status cells name total
  [[ -f "$DIR/zone" && -f "$DIR/ready" && -z "${DISCARD:-}" ]] || return 0
  ZONE=$(cat "$DIR/zone")
  exists compute instances describe "$LAB-driver" --zone "$ZONE" || return 0
  if state=$(retry 3 run_state) && { [[ "$state" == none ]] || {
      read -r status cells name total <<<"$state"
      echo "Saving $cells of $total measurements from the driver first ($status)"
      collect "$name" "$total"; }; }; then
    return 0
  fi
  echo 'Could not save the results on the driver, so nothing was deleted. To delete anyway: DISCARD=1 bash deploy/gcp.sh down' >&2
  exit 1
}

down() {
  local rule name place
  confirm "${1:-}"
  save_results
  # Look everything up by name in all locations. Never rely on ZONE here.
  while read -r name place; do
    [[ -z "$name" ]] || gone "cluster in $place" gc container clusters delete "$name" --zone "$place" &
  done < <(gc container clusters list --filter "name=$LAB" --format 'value(name,location)')
  while read -r name place; do
    [[ -z "$name" ]] || gone "$name" gc compute instances delete "$name" --zone "$place" &
  done < <(gc compute instances list --filter "name~^$LAB- AND networkInterfaces.network~/$LAB\$" --format 'value(name,zone.basename())')
  wait
  while read -r name; do
    place=${name#*/locations/}
    [[ -z "$name" ]] || gone "registry in ${place%%/*}" gc artifacts repositories delete "$LAB" --location "${place%%/*}"
  done < <(gc artifacts repositories list --location all --filter "name~/$LAB\$" --format 'value(name)')
  if exists iam service-accounts describe "$SA"; then
    gone 'role binding' gc projects remove-iam-policy-binding "$PROJECT" --member "serviceAccount:$SA" \
      --role roles/container.defaultNodeServiceAccount --condition None >/dev/null
    gone 'service account' gc iam service-accounts delete "$SA"
  fi
  # The network is dedicated to this lab, so every rule on it goes too.
  for rule in $(gc compute firewall-rules list --filter "network~/$LAB\$" --format 'value(name)'); do
    gone "firewall rule $rule" gc compute firewall-rules delete "$rule"
  done
  if exists compute networks describe "$LAB"; then
    while read -r name place; do
      [[ -z "$name" ]] || gone "subnet in $place" gc compute networks subnets delete "$name" --region "$place"
    done < <(gc compute networks subnets list --network "$LAB" --format 'value(name,region.basename())')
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
  all|check|up) load_zone; "$1" ;;
  run) load_zone; run "${2:-}" ;;
  status) status ;;
  down) down "${2:-}" ;;
  *) sed -n '2,10p' "$(basename "$0")"; exit 1 ;;
esac
