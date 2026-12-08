#!/usr/bin/env bash
# Portal veritabanı yedeği (son 14 gün tutulur). Cron örneği kur.sh sonunda yazar.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p yedekler
F="yedekler/arsin_$(date +%Y%m%d_%H%M%S).sql.gz"
docker compose exec -T db pg_dump -U arsin arsin_portal | gzip > "$F"
# Yüklenen belgeler (sözleşme / imzalı izin formları)
B="yedekler/belgeler_$(date +%Y%m%d_%H%M%S).tar.gz"
docker compose exec -T app tar -czf - -C /srv/veri belgeler > "$B" 2>/dev/null || rm -f "$B"
find yedekler \( -name 'arsin_*.sql.gz' -o -name 'belgeler_*.tar.gz' \) -mtime +14 -delete
echo "Yedek alındı: $F ($(du -h "$F" | cut -f1))"
