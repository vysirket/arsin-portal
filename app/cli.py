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
    a = ap.parse_args()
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
