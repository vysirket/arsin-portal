#!/usr/bin/env bash
# Access (data.mdb) verisini portala aktarır. DİKKAT: portaldaki mevcut verinin yerine geçer.
# Kullanım:  bash deploy/aktar.sh /root/data.mdb
set -euo pipefail
cd "$(dirname "$0")/.."
MDB=$(realpath "${1:?Kullanım: bash deploy/aktar.sh /yol/data.mdb}")
[ -f "$MDB" ] || { echo "Dosya yok: $MDB"; exit 1; }
read -r -p "Portaldaki tüm firma verisi silinip Access'ten yeniden aktarılacak (kullanıcılar korunur). Devam? [e/H] " C < /dev/tty
[ "$C" = "e" ] || [ "$C" = "E" ] || { echo "Vazgeçildi."; exit 0; }
bash "$(dirname "$0")/yedekle.sh" || true
chmod a+r "$MDB"
docker compose run --rm -v "$MDB":/veri/data.mdb:ro app python -m app.access_import /veri/data.mdb --sifirla
echo "Aktarım tamam. Güvenlik için data.mdb dosyasını sunucudan silebilirsiniz:  rm \"$MDB\""
