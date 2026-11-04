#!/usr/bin/env bash
# Arsin OSB Yatırımcı Portalı — ilk kurulum (Noven Gateway'in çalıştığı sunucuda)
# Kullanım (depo klasöründe):  bash deploy/kur.sh
# Gateway'in container'larına, .env'ine ve veritabanına dokunmaz.
# Tek değişiklik: Gateway Caddyfile'ının SONUNA portal için bir site bloğu ekler (önce yedek alır, doğrular).
set -euo pipefail
cd "$(dirname "$0")/.."

say() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mHATA: %s\033[0m\n' "$*"; exit 1; }

command -v docker >/dev/null || die "Docker bulunamadı."

# 1) Gateway'in Caddy container'ını ve ağını bul
CADDY=$(docker ps --format '{{.Names}} {{.Image}}' | awk '$2 ~ /^caddy/ {print $1; exit}')
[ -n "$CADDY" ] || die "Çalışan bir Caddy container'ı bulunamadı. Gateway çalışıyor mu? (docker ps)"
NET=$(docker inspect -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$CADDY" | awk '{print $1}')
CADDYFILE=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/caddy/Caddyfile"}}{{.Source}}{{end}}{{end}}' "$CADDY")
say "Caddy: $CADDY · ağ: $NET · Caddyfile: ${CADDYFILE:-?}"

# 2) .env
alan_adi_gecerli() { [[ "$1" =~ ^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?(\.[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?)+$ ]]; }
# Eski/bozuk .env: alan adı satırı geçersizse düzelt
if [ -f .env ]; then
  ESKI=$(grep -m1 '^ARSIN_DOMAIN=' .env | cut -d= -f2- | tr -d '"')
  if ! alan_adi_gecerli "$ESKI"; then
    echo "UYARI: .env içindeki alan adı geçersiz ('$ESKI'); düzeltiliyor."
    DOM=""
    until alan_adi_gecerli "$DOM"; do read -r -p "Portal alan adı [arsin.ylmzveli.uk]: " DOM < /dev/tty; DOM=${DOM:-arsin.ylmzveli.uk}; done
    sed -i "s|^ARSIN_DOMAIN=.*|ARSIN_DOMAIN=\"$DOM\"|" .env
  fi
fi
if [ ! -f .env ]; then
  DOM=""
  until alan_adi_gecerli "$DOM"; do
    read -r -p "Portal alan adı [arsin.ylmzveli.uk]: " DOM < /dev/tty; DOM=${DOM:-arsin.ylmzveli.uk}
    alan_adi_gecerli "$DOM" || echo "Geçersiz alan adı: $DOM"
  done
  cat > .env <<ENV
ARSIN_DOMAIN="$DOM"
POSTGRES_PASSWORD="$(openssl rand -hex 24)"
SESSION_SECRET="$(openssl rand -hex 48)"
GATEWAY_NETWORK="$NET"
ENV
  chmod 600 .env
  say ".env oluşturuldu (parolalar rastgele üretildi)."
else
  grep -q '^GATEWAY_NETWORK=..' .env || sed -i "s/^GATEWAY_NETWORK=.*/GATEWAY_NETWORK=\"$NET\"/" .env
fi
# .env çalıştırılmaz, yalnız değerler okunur
ARSIN_DOMAIN=$(grep -m1 '^ARSIN_DOMAIN=' .env | cut -d= -f2- | tr -d '"')

# 3) Portalı başlat
say "Portal container'ları kuruluyor..."
docker compose up -d --build
for i in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8100/saglik >/dev/null 2>&1 && break; sleep 2
done
curl -fsS http://127.0.0.1:8100/saglik >/dev/null || die "Portal açılmadı. Günlük: docker compose logs --tail 50 app"
say "Portal çalışıyor (sunucu içinden: http://127.0.0.1:8100)."

# 4) Caddy'ye site bloğu ekle (yalnız yoksa)
if [ -z "$CADDYFILE" ] || [ ! -f "$CADDYFILE" ]; then
  echo "Caddyfile yolu bulunamadı; şu bloğu Gateway Caddyfile'ının sonuna elle ekleyin:"
  cat deploy/Caddyfile.arsin | sed "s/{\$ARSIN_DOMAIN}/$ARSIN_DOMAIN/"
elif grep -q "# arsin-portal" "$CADDYFILE"; then
  say "Caddyfile'da portal bloğu zaten var."
else
  YEDEK="$CADDYFILE.yedek-$(date +%Y%m%d%H%M%S)"
  cp "$CADDYFILE" "$YEDEK"
  # '>>' ile eklenir: dosyanın inode'u değişmez, Caddy container'ı değişikliği görür
  { echo; sed "s/{\$ARSIN_DOMAIN}/$ARSIN_DOMAIN/" deploy/Caddyfile.arsin; } >> "$CADDYFILE"
  if docker exec "$CADDY" caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
    docker exec "$CADDY" caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
    say "Caddy güncellendi. Yedek: $YEDEK"
  else
    cat "$YEDEK" > "$CADDYFILE"
    die "Caddy yapılandırması doğrulanamadı; Caddyfile eski haline getirildi. Gateway etkilenmedi."
  fi
fi

say "Kurulum tamam. Sıradaki adımlar:"
cat <<MSG
  1) Access verisini aktarın:   bash deploy/aktar.sh /yol/data.mdb
  2) Yönetici kullanıcı ekleyin: docker compose exec app python -m app.cli kullanici-ekle --kullanici veli --ad "Veli Yılmaz" --rol yonetici
  3) Tarayıcıda açın:            https://$ARSIN_DOMAIN   (DNS kaydı sunucuya yönlenmiş olmalı)
  4) Günlük yedek (cron):        (crontab -l; echo "30 3 * * * bash $PWD/deploy/yedekle.sh >> $PWD/yedekler/yedek.log 2>&1") | crontab -
MSG
