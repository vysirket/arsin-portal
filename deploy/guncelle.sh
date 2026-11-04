#!/usr/bin/env bash
# Tek komutla güncelleme:  bash /opt/arsin-portal/deploy/guncelle.sh
set -euo pipefail
cd "$(dirname "$0")/.."
git pull --ff-only
docker compose up -d --build
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8100/saglik >/dev/null 2>&1; then echo "Hazır."; git log --oneline -1; exit 0; fi
  sleep 2
done
echo "UYARI: Portal 60 sn içinde yanıt vermedi. Günlük: docker compose logs --tail 50 app"; exit 1
