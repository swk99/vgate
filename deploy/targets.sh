#!/usr/bin/env bash
# Freeze the direct endpoint order for a single trial, never silently rehash.
set -euo pipefail
: "${CONTEXT:?select kubectl context explicitly}"
kubectl --context "$CONTEXT" -n vgate-lab get pods -l "app=${CHECKER:-vgate}" -o json | python3 -c '
import ipaddress,json,sys
pods=sorted(json.load(sys.stdin)["items"],key=lambda p:p["metadata"]["name"])
if len(pods)!=3:
    sys.exit("Expected three pods")
urls=[]
for pod in pods:
    status=pod["status"]
    if pod["metadata"].get("deletionTimestamp") or not any(
        c["type"]=="Ready" and c["status"]=="True" for c in status.get("conditions",[])):
        sys.exit("Unstable membership")
    ip=ipaddress.IPv4Address(status["podIP"])
    if not ip.is_private:
        sys.exit("Expected internal pod address")
    urls.append("http://%s:8080"%ip)
print(",".join(urls))'
