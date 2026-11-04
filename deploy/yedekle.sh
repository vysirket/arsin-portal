#!/usr/bin/env bash
# Portal veritabanı yedeği (son 14 gün tutulur). Cron örneği kur.sh sonunda yazar.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p yedekler
F="yedekler/arsin_$(date +%Y%m%d_%H%M%S).sql.gz"
docker compose exec -T db pg_dump -U arsin arsin_portal | gzip > "$F"
find yedekler -name 'arsin_*.sql.gz' -mtime +14 -delete
echo "Yedek alındı: $F ($(du -h "$F" | cut -f1))"
