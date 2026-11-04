#!/usr/bin/env bash
# Portal bloğunu Gateway Caddyfile'ından çıkarır (geri alma). Gateway'in kendi bloğuna dokunmaz.
set -euo pipefail
CADDY=$(docker ps --format '{{.Names}} {{.Image}}' | awk '$2 ~ /^caddy/ {print $1; exit}')
CADDYFILE=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/caddy/Caddyfile"}}{{.Source}}{{end}}{{end}}' "$CADDY")
cp "$CADDYFILE" "$CADDYFILE.yedek-$(date +%Y%m%d%H%M%S)"
sed '/^# arsin-portal/,/^# \/arsin-portal/d' "$CADDYFILE" > /tmp/Caddyfile.yeni
cat /tmp/Caddyfile.yeni > "$CADDYFILE"
docker exec "$CADDY" caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
echo "Portal bloğu kaldırıldı."
