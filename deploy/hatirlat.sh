#!/usr/bin/env bash
# Günlük sözleşme bitiş / ödeme hatırlatma e-postası. Cron örneği (her gün 08:10):
#   10 8 * * * cd /opt/arsin-portal && bash deploy/hatirlat.sh >> /var/log/arsin-hatirlat.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== $(date '+%F %T')"
docker compose exec -T app python -m app.cli hatirlat
