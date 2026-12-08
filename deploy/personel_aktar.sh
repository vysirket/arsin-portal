#!/usr/bin/env bash
# Personel listesi ve kullanılmış izinleri (izin takip Excel'i) portala aktarır.
# Kullanım:  bash deploy/personel_aktar.sh /root/izin.xlsx [--sifirla]
#   --sifirla : mevcut personel ve izin kayıtlarını silip baştan aktarır (kullanıcı hesapları korunur, bağlantıları kalkar)
# Tekrar çalıştırılabilir: zaten aktarılmış izinler ikinci kez eklenmez.
set -euo pipefail
cd "$(dirname "$0")/.."
XLSX=$(realpath "${1:?Kullanım: bash deploy/personel_aktar.sh /yol/izin.xlsx [--sifirla]}")
[ -f "$XLSX" ] || { echo "Dosya yok: $XLSX"; exit 1; }
bash "$(dirname "$0")/yedekle.sh" || true
chmod a+r "$XLSX"
docker compose run --rm -v "$XLSX":/veri/izin.xlsx:ro app python -m app.izin_import /veri/izin.xlsx ${2:-}
echo "Aktarım tamam. Excel TC kimlik numaraları içerir; sunucudan silin:  rm \"$XLSX\""
