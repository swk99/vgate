#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${IMAGE:?set the Artifact Registry image}" "${LOAD_IP:?private IPv4 of driver}" "${CONFIG:?path to private env file}" "${CONTEXT:?explicit kubectl context}"
[[ "$IMAGE" =~ ^[a-zA-Z0-9./:@_-]+$ ]]
python3 -c 'import ipaddress,sys; a=ipaddress.IPv4Address(sys.argv[1]); assert a.is_private' "$LOAD_IP"
for var in STORE VGATE_KEY REDIS_PASSWORD; do grep -Eq "^${var}=.+" "$CONFIG"; done
grep -Eq '^VGATE_KEY=.{32,}$' "$CONFIG"
if grep -q '^REPLAY=' "$CONFIG" && ! grep -Eq '^REPLAY=(redis|local)$' "$CONFIG"; then
  echo 'Invalid REPLAY backend' >&2
  exit 1
fi
# CHECKER and CPU_REQUEST let several checker sets share one cluster.
CHECKER=${CHECKER:-vgate}
[[ "$CHECKER" =~ ^[a-z][a-z0-9-]*$ ]]
k=(kubectl --context "$CONTEXT")
"${k[@]}" create namespace vgate-lab --dry-run=client -o yaml | "${k[@]}" apply -f -
"${k[@]}" -n vgate-lab create secret generic "$CHECKER-config" --from-env-file="$CONFIG" --dry-run=client -o yaml | "${k[@]}" apply -f -
selector=$CHECKER
if grep -qx 'REPLAY=local' "$CONFIG"; then
  selector=disabled-local-use-direct-pod-ips
fi
manifest=$(cat gke.yaml)
if [[ -n "${DIRECT_ONLY:-}" ]]; then
  # The driver reaches pods directly, so skip the billed load balancer.
  manifest=${manifest%%$'\n---\n'*}
fi
sed -e "s|selector: {app: vgate}|selector: {app: $selector}|" -e "s|app: vgate}|app: $CHECKER}|" \
  -e "s|name: vgate$|name: $CHECKER|" -e "s|name: vgate-config|name: $CHECKER-config|" -e "s|cpu: 500m|cpu: ${CPU_REQUEST:-500m}|" -e "s|VGATE_IMAGE|$IMAGE|g" -e "s|LOAD_IP|$LOAD_IP|g" <<<"$manifest" | "${k[@]}" apply -f -
"${k[@]}" -n vgate-lab rollout restart "deployment/$CHECKER"
"${k[@]}" -n vgate-lab rollout status "deployment/$CHECKER" --timeout=5m
if [[ -z "${DIRECT_ONLY:-}" ]]; then
  "${k[@]}" -n vgate-lab get svc "$CHECKER"
fi
