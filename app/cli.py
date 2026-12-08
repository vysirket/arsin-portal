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
    k = sub.add_parser("kullanici-ekle", help="Kullanıcı ekler; varsa günceller (parolayı sıfırlar)")
    k.add_argument("--kullanici", required=True)
    k.add_argument("--ad", required=True)
    k.add_argument("--rol", default="personel", choices=["yonetici", "personel", "salt_okuma", "calisan"])
    k.add_argument("--parola")
    k.add_argument("--personel", help="Bağlanacak personelin adı soyadı (portaldaki gibi)")
    k.add_argument("--izin-rol", choices=["asistan", "mudur"])
    k.add_argument("--kademe", choices=["personel", "birim_amiri", "mudur"], help="Bağlanan personelin kademesini de değiştirir")
    k.add_argument("--sozlesme", action="store_true", help="Sözleşme takibi yetkisi")
    k.add_argument("--parola-sabit", action="store_true", help="İlk girişte parola değiştirme istenmesin")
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
        parola = a.parola or getpass.getpass("Parola: ")
        if len(parola) < 10:
            print("UYARI: Parola 10 karakterden kısa. Yalnız test için kullanın, canlıya geçmeden değiştirin.")
        h = bcrypt.hashpw(parola.encode(), bcrypt.gensalt()).decode()
        with psycopg.connect(DATABASE_URL) as con:
            pid = None
            if a.personel:
                r = con.execute("SELECT id FROM personel WHERE lower(ad_soyad)=lower(%s)", (a.personel,)).fetchone()
                if not r:
                    raise SystemExit(f"Personel bulunamadı: {a.personel}")
                pid = r[0]
                con.execute("UPDATE kullanici SET personel_id=NULL WHERE personel_id=%s AND kullanici_adi<>%s", (pid, a.kullanici))
                if a.kademe:
                    con.execute("""UPDATE personel SET kademe=%s,
                                   birim_sorumlusu_id = CASE WHEN %s='mudur' THEN NULL ELSE birim_sorumlusu_id END,
                                   talep_acan = CASE WHEN %s='mudur' THEN 'kendisi' ELSE talep_acan END WHERE id=%s""",
                                (a.kademe, a.kademe, a.kademe, pid))
            con.execute("""INSERT INTO kullanici (kullanici_adi, ad_soyad, parola_hash, rol, personel_id, izin_rol, sozlesme_yetki, parola_degistir, aktif)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,true)
                           ON CONFLICT (kullanici_adi) DO UPDATE SET ad_soyad=EXCLUDED.ad_soyad, parola_hash=EXCLUDED.parola_hash, rol=EXCLUDED.rol,
                             personel_id=coalesce(EXCLUDED.personel_id, kullanici.personel_id), izin_rol=EXCLUDED.izin_rol,
                             sozlesme_yetki=EXCLUDED.sozlesme_yetki, parola_degistir=EXCLUDED.parola_degistir, aktif=true""",
                        (a.kullanici.lower(), a.ad, h, a.rol, pid, a.izin_rol, a.sozlesme or a.rol == "yonetici", not a.parola_sabit))
        print(f"Kullanıcı hazır: {a.kullanici} ({a.rol}{', ' + a.izin_rol if a.izin_rol else ''}{', personel: ' + a.personel if a.personel else ''})")

if __name__ == "__main__":
    main()
