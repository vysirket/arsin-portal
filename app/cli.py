"""Yönetim komutları.

python -m app.cli kullanici-ekle --kullanici ali --ad "Ali Veli" [--rol yonetici] [--parola ...]
"""
import argparse
import getpass

import bcrypt
import psycopg

from .db import DATABASE_URL


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="komut", required=True)
    k = sub.add_parser("kullanici-ekle")
    k.add_argument("--kullanici", required=True)
    k.add_argument("--ad", required=True)
    k.add_argument("--rol", default="personel", choices=["yonetici", "personel", "salt_okuma"])
    k.add_argument("--parola")
    sub.add_parser("migrate", help="Veritabanı şemasını kurar / günceller")
    sub.add_parser("hatirlat", help="Sözleşme bitiş/ödeme hatırlatma e-postasını gönderir (günlük cron)")
    a = ap.parse_args()
    if a.komut == "hatirlat":
        import re
        from psycopg.rows import dict_row
        from . import eposta, hatirlatma
        with psycopg.connect(DATABASE_URL, row_factory=dict_row) as con:
            o = hatirlatma.ozet(con)
            r = con.execute("SELECT deger FROM ayar WHERE anahtar='hatirlatma_eposta'").fetchone()
        alicilar = [x for x in re.split(r"[,;\s]+", (r or {}).get("deger") or "") if "@" in x]
        metin = hatirlatma.eposta_metni(o, eposta.portal_url())
        if not metin:
            print("Hatırlatılacak kayıt yok.")
        elif not alicilar:
            print("Ayarlar sayfasında hatırlatma e-posta adresi tanımlı değil.")
        else:
            ok = eposta.gonder(alicilar, "Arsin OSB – sözleşme ve ödeme hatırlatması", metin)
            print("Gönderildi." if ok else "Gönderilemedi (SMTP ayarlarını kontrol edin).")
            print(metin)
        return
    if a.komut == "migrate":
        import os
        with psycopg.connect(DATABASE_URL) as con:
            con.execute(open(os.path.join(os.path.dirname(__file__), "schema.sql"), encoding="utf-8").read())
        print("Şema güncel.")
        return
    if a.komut == "kullanici-ekle":
        parola = a.parola or getpass.getpass("Parola (en az 10 karakter): ")
        if len(parola) < 10:
            raise SystemExit("Parola en az 10 karakter olmalı.")
        h = bcrypt.hashpw(parola.encode(), bcrypt.gensalt()).decode()
        with psycopg.connect(DATABASE_URL) as con:
            con.execute("""INSERT INTO kullanici (kullanici_adi, ad_soyad, parola_hash, rol) VALUES (%s,%s,%s,%s)
                           ON CONFLICT (kullanici_adi) DO UPDATE SET ad_soyad=EXCLUDED.ad_soyad, parola_hash=EXCLUDED.parola_hash, rol=EXCLUDED.rol""",
                        (a.kullanici, a.ad, h, a.rol))
        print(f"Kullanıcı hazır: {a.kullanici} ({a.rol})")


if __name__ == "__main__":
    main()
