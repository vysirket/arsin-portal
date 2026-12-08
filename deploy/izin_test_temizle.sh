#!/usr/bin/env bash
# Test sırasında açılan izin taleplerini, yüklenen izin evraklarını ve bildirimleri siler.
# Excel'den aktarılan izinler, personel, birimler, kullanıcılar, form düzenleri ve sözleşmeler korunur.
# Önce yedek alır, silmeden önce sayıları gösterip onay ister.
set -euo pipefail
cd "$(dirname "$0")/.."
bash deploy/yedekle.sh
docker compose exec app python -m app.cli izin-test-temizle < /dev/tty
