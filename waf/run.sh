#!/usr/bin/env bash
# Run on a dedicated Linux Docker host. No published ports.
set -eu
cd "$(dirname "$0")/.."
dir=$(mktemp -d)
net=vgate-$(basename "$dir" | tr . -)
py=python:3.12-slim
crs=${CRS_IMAGE:-owasp/modsecurity-crs:nginx}
cleanup() {
  docker rm -f "$net-waf" "$net-back" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
  rm -rf "$dir"
}
trap cleanup EXIT
mkdir "$dir/waf"
cp gate.py summary.py test_waf_boundary.py "$dir/"
cp waf/*.py "$dir/waf/"
echo 'SecRule REQUEST_HEADERS:X-Lab-Deny "@streq yes" "id:10001,phase:1,deny,status:403,log"' > "$dir/control.conf"
docker network create --internal "$net" >/dev/null
args=(--network "$net" -v "$dir:/lab:ro" -w /lab)
docker run --rm "${args[@]}" "$py" python -m unittest test_waf_boundary
docker run -d "${args[@]}" --name "$net-back" --network-alias backend "$py" python -m waf.lab serve >/dev/null
docker run -d --network "$net" --name "$net-waf" --network-alias firewall \
  -v "$dir/control.conf:/etc/modsecurity.d/owasp-crs/rules/REQUEST-900-EXCLUSION-RULES-BEFORE-CRS.conf:ro" \
  -e BACKEND=http://backend:9000 -e MODSEC_RULE_ENGINE=On "$crs" >/dev/null
docker image inspect --format '{{json .RepoDigests}}' "$py" "$crs" >&2
docker run --rm "${args[@]}" "$py" python -m waf.lab measure firewall || {
  docker logs --tail 25 "$net-waf" >&2
  exit 1
}
