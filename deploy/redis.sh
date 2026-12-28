#!/usr/bin/env bash
# Dedicated disposable Linux VM, Docker installed. No public firewall rule.
set -euo pipefail
: "${PRIVATE_IP:?}" "${REDIS_PASSWORD:?}"
[[ "$REDIS_PASSWORD" =~ ^[a-zA-Z0-9_-]{32,}$ ]]
python3 -c 'import ipaddress,sys; assert ipaddress.IPv4Address(sys.argv[1]).is_private' "$PRIVATE_IP"
umask 077
mkdir -p "$HOME/.vgate"
cfg="$HOME/.vgate/redis.conf"
printf 'requirepass %s\nsave ""\nappendonly no\n' "$REDIS_PASSWORD" > "$cfg"
chmod 700 "$HOME/.vgate"
chmod 600 "$cfg"
docker run -d --user "$(id -u):$(id -g)" --name vgate-redis -p "$PRIVATE_IP:6379:6379" \
  -v "$cfg:/etc/redis-lab.conf:ro" redis:7.4-alpine redis-server /etc/redis-lab.conf
