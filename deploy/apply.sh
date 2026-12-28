#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${IMAGE:?set the Artifact Registry image}" "${LOAD_IP:?private IPv4 of driver}" "${CONFIG:?path to private env file}" "${CONTEXT:?explicit kubectl context}"
[[ "$IMAGE" =~ ^[a-zA-Z0-9./:@_-]+$ ]]
python3 -c 'import ipaddress,sys; a=ipaddress.IPv4Address(sys.argv[1]); assert a.is_private' "$LOAD_IP"
for var in STORE VGATE_KEY REDIS_PASSWORD; do grep -Eq "^${var}=.+" "$CONFIG"; done
grep -Eq '^VGATE_KEY=.{32,}$' "$CONFIG"
if grep -q '^REPLAY=' "$CONFIG" && ! grep -qx 'REPLAY=redis' "$CONFIG"; then
  echo 'Three replicas require shared admission' >&2
  exit 1
fi
k=(kubectl --context "$CONTEXT")
"${k[@]}" create namespace vgate-lab --dry-run=client -o yaml | "${k[@]}" apply -f -
"${k[@]}" -n vgate-lab create secret generic vgate-config --from-env-file="$CONFIG" --dry-run=client -o yaml | "${k[@]}" apply -f -
sed -e "s|VGATE_IMAGE|$IMAGE|g" -e "s|LOAD_IP|$LOAD_IP|g" gke.yaml | "${k[@]}" apply -f -
"${k[@]}" -n vgate-lab rollout restart deployment/vgate
"${k[@]}" -n vgate-lab rollout status deployment/vgate --timeout=5m
"${k[@]}" -n vgate-lab get svc vgate
