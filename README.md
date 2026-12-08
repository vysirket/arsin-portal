# Arsin OSB Yatırımcı Portalı

Trabzon Arsin OSB'nin Access veritabanının (`data.mdb`) yerini alan web uygulaması.
FastAPI + PostgreSQL + sunucu tarafı sayfalar (Noven Gateway ile aynı teknoloji).

## Neler var

| Bölüm | İçerik |
|---|---|
| Özet | Firma, parsel, alan, istihdam rakamları; durum ve sektör dağılımı; takip gerektirenler |
| Firmalar | Arama, filtre (durum, sektör, malik/kiracı, eksik belge), Excel; firma kartı ve düzenleme, değişiklik geçmişi |
| Firma kartı | İletişim, NACE, ticaret sicil, parseller, ruhsat/izinler, çevre, istihdam, dış ticaret, **yıllara göre veriler + grafik** |
| Hazır listeler | 13 liste: adres, üretimdeki firmalar, sektörel dağılım (×3), ithalat-ihracat-kapasite, tapu, çalışanlar, parsel, kiracılar, arsa tahsisi, adres kodu, firma isimleri — yazdır/PDF ve Excel |
| Etiketler | 6 grup (tüm firmalar, üretimdekiler, parsel sahipleri, Arsin protokol, Trabzon protokol, Yönetim Kurulu) × 3 etiket kağıdı (A4 3×7, 3×8, 2×7) |
| İstatistik | Son 5 yılın çalışan, kadın çalışan ve ihracat toplamları |
| Rehber | Protokol, basın, yönetim kurulu, kurumlar, telefon rehberi |
| Eğitimler | Eğitim / toplantı kayıtları (ekle, düzenle) |
| Veri kontrol | Access aktarımında birleştirilen ve eksik kayıtlar |

**İdari İşler** (sol menüde ayrı grup):

| Bölüm | İçerik |
|---|---|
| İzinler | Üstteki kişi seçiciyle "Ben" ve ekibim / tüm personel arasında geçiş: bakiye, izin geçmişi, talep (birim amiri ekibi adına açar) |
| İmzalı evrak yükle | Personel seçilir, her iznin yanına taranmış imzalı form yüklenir (Excel'den gelen eski izinler dahil) |
| İzin formları | FR.27 / FR.28 ekranda düzenlenir; kaydedilen düzen sonraki tüm formlarda kullanılır, eski sürümlere dönülebilir |
| Birimler | Birim listesi; birim yapısı Excel şablonu portaldan indirilir, doldurulup yüklenir |
| İzin onayları | Personel → Birim sorumlusu → Yönetici asistanı (FR.27/FR.28 formu + ön yazı) → Müdür. İmzalı belge yüklenir; e-posta bildirimi |
| Personel ve izinler | Personel kartı, yıllara göre hak ediş, izin arşivi, geçmiş izin işleme, Excel |
| Resmi tatiller | Gün hesabında düşülen tatiller (arife yarım gün) |
| Sözleşme takibi | Kurum/firma, hizmet türü, süre, bedel, ödeme periyodu ve planı, ödeme durumu, belge yükleme, bitiş/ödeme uyarıları |
| Yönetim | Kullanıcılar (rol, izin rolü, sözleşme yetkisi, personelden toplu hesap), ayarlar (ön yazı şablonu, hatırlatma alıcıları) |

Yıllık izin hakkı: 1–5. yıl 14, 6–14. yıl 20, 15. yıl ve sonrası 26 gün; hak ediş tarihinde 50 yaş ve üzeri 26 gün.
Hak her işe giriş yıl dönümünde eklenir, kullanılmayan izin birikir. Gün sayısı hafta içi günlerden resmi tatiller düşülerek hesaplanır;
mazeret izni yıllık izinden düşmez.

## Sunucuya kurulum (Noven Gateway'in çalıştığı sunucu)

Portal, Gateway'den **ayrı bir Docker projesidir**: kendi veritabanı ve volume'u vardır, Gateway'in
container'larına, `.env`'ine ve veritabanına dokunmaz. Tek ortak nokta Caddy'dir: `kur.sh`, Gateway
Caddyfile'ının **sonuna** portal için bir site bloğu ekler (önce yedek alır, `caddy validate` ile doğrular,
hata olursa eski haline getirir).

Ön koşul: alan adının (ör. `arsin.ylmzveli.uk`) DNS A kaydı sunucunun IP'sine yönlenmiş olmalı.

```bash
# 1) Kodu indir
cd /opt && git clone https://github.com/vysirket/arsin-portal.git && cd arsin-portal

# 2) Kur (alan adını sorar, parolaları kendisi üretir, Caddy'ye bloğu ekler)
bash deploy/kur.sh

# 3) Access verisini aktar (data.mdb'yi önce sunucuya kopyalayın, ör. WinSCP ile /root/data.mdb)
bash deploy/aktar.sh /root/data.mdb

# 4) Yönetici kullanıcı
docker compose exec app python -m app.cli kullanici-ekle --kullanici veli --ad "Veli Yılmaz" --rol yonetici
```

Günlük işler:

| İş | Komut |
|---|---|
| Güncelleme | `bash deploy/guncelle.sh` |
| Personel ve izin Excel'ini aktarma | `bash deploy/personel_aktar.sh /root/izin.xlsx` (sonra Excel'i silin) |
| Günlük sözleşme hatırlatma e-postası (cron) | `10 8 * * * cd /opt/arsin-portal && bash deploy/hatirlat.sh >> /var/log/arsin-hatirlat.log 2>&1` |
| Yedek | `bash deploy/yedekle.sh` (veritabanı + yüklenen belgeler, yedekler/ klasörü, 14 gün) |
| Günlük | `docker compose logs --tail 50 app` |
| Kullanıcı ekle / parola sıfırla | `docker compose exec app python -m app.cli kullanici-ekle --kullanici ali --ad "Ali Veli" --rol yonetici [--personel "Ali VELİ"] [--izin-rol asistan\|mudur] [--parola-sabit]` |
| Sunucu içinden deneme | `curl http://127.0.0.1:8100/saglik` |
| Caddy bloğunu kaldırma (geri alma) | `bash deploy/caddy-kaldir.sh` |
| Portalı tamamen durdurma | `docker compose down` (veri volume'da kalır) |

> `data.mdb` ve `.env` GitHub'a gönderilmez (`.gitignore`). Access verisinde kişisel bilgiler var;
> aktarımdan sonra `data.mdb`'yi ve personel Excel'ini (TC kimlik numaraları) sunucudan silin.
> E-posta bildirimleri için `.env`'e `SMTP_*` değerlerini girip `docker compose up -d` çalıştırın. Portal şifreleri aktarımda bcrypt ile özetlenir.

## Geliştirme

```bash
pip install -r requirements.txt
export DATABASE_URL=postgresql://arsin:arsin@localhost:5432/arsin_portal
python -m app.cli migrate
python -m app.access_import /yol/data.mdb --sifirla   # mdbtools gerekir
python -m app.cli kullanici-ekle --kullanici demo --ad "Demo" --rol yonetici
uvicorn app.main:app --reload --port 8010
```

### Giriş güvenliği
Girişte "Ben robot değilim" kutusu ve resimli doğrulama kodu istenir; aynı IP ya da kullanıcı adıyla 10 dakikada 5 hatalı denemede
giriş 10 dakika kilitlenir. `GIRIS_DOGRULAMA=0` yalnız yerel otomatik testler içindir, sunucuda **kullanılmaz**.
