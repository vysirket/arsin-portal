"""OSB personel yıllık izin Excel tablosunu aktarır.

Kullanım:  python -m app.izin_import /yol/OSB_Personeli_Yillik_izin_tablosu.xlsx [--sifirla]

- 'PERSONEL LİSTESİ' sayfası → personel (ad, TC, işe giriş, doğum tarihi)
- 'KULLANILAN İZİNLER' sayfası → onaylanmış yıllık izin kayıtları (başlama tarihi + gün)
- Aynı kişinin farklı yazılmış adları (büyük/küçük harf, boşluk) tek personelde birleşir.
--sifirla: önce tüm personel/izin kayıtlarını siler (kullanıcılar korunur, personel bağlantıları kopar).
"""
from __future__ import annotations

import re
import sys
from datetime import date, datetime

import openpyxl
import psycopg

from .db import DATABASE_URL

TR_UST = str.maketrans("iıçğöşü", "İIÇĞÖŞÜ")


def anahtar(ad: str) -> str:
    return re.sub(r"\s+", " ", str(ad).translate(TR_UST).upper().strip())


def guzel_ad(ad: str) -> str:
    """'HAKKI YAZICI' → 'Hakkı YAZICI' (soyad büyük harf, OSB yazımı)."""
    parcalar = re.sub(r"\s+", " ", str(ad).strip()).split(" ")
    if len(parcalar) < 2:
        return parcalar[0]
    kucuk = str.maketrans("İIÇĞÖŞÜ", "iıçğöşü")
    adlar = [p[:1] + p[1:].translate(kucuk).lower() for p in parcalar[:-1]]
    return " ".join(adlar + [parcalar[-1].translate(TR_UST).upper()])


def tarih(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        for f in ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(v.strip(), f).date()
            except ValueError:
                pass
        rakam = re.sub(r"\D", "", v)
        if len(rakam) == 8:  # '19.112020' gibi eksik noktalı yazımlar
            try:
                return datetime.strptime(rakam, "%d%m%Y").date()
            except ValueError:
                pass
    return None


def calistir(yol: str, sifirla: bool) -> None:
    wb = openpyxl.load_workbook(yol, data_only=True)
    pl = wb["PERSONEL LİSTESİ"]
    personeller = {}
    for r in range(3, pl.max_row + 1):
        ad = pl.cell(r, 2).value
        giris = tarih(pl.cell(r, 4).value)
        if not ad or not giris:
            continue
        tc = pl.cell(r, 3).value
        personeller[anahtar(ad)] = dict(ad_soyad=guzel_ad(ad), tc_no=str(tc).split(".")[0] if tc else None,
                                        ise_giris=giris, dogum_tarihi=tarih(pl.cell(r, 5).value))

    ki = wb["KULLANILAN İZİNLER"]
    izinler: dict[str, list] = {}
    eslesmeyen = set()
    okunamayan: list[str] = []
    for r in range(3, ki.max_row + 1):
        ad = ki.cell(r, 1).value
        if not ad or anahtar(ad) == "AD SOYAD":
            continue
        k = anahtar(ad)
        if k not in personeller:
            eslesmeyen.add(str(ad).strip())
            continue
        c = 3
        while c < ki.max_column:
            ham, g = ki.cell(r, c).value, ki.cell(r, c + 1).value
            t = tarih(ham)
            if ham and g not in (None, "", 0) and not t:
                okunamayan.append(f"{str(ad).strip()}: '{ham}' ({g} gün)")
            if t and g not in (None, "", 0):
                izinler.setdefault(k, []).append((t, float(str(g).replace(",", "."))))
            c += 2

    with psycopg.connect(DATABASE_URL) as con, con.cursor() as cur:
        if sifirla:
            cur.execute("UPDATE kullanici SET personel_id=NULL")
            cur.execute("DELETE FROM belge WHERE tablo='izin'")
            cur.execute("DELETE FROM izin")
            cur.execute("DELETE FROM personel")
        n_p = n_i = 0
        for k, p in personeller.items():
            cur.execute("SELECT id FROM personel WHERE tc_no IS NOT DISTINCT FROM %s AND ise_giris=%s AND upper(ad_soyad)=upper(%s)",
                        (p["tc_no"], p["ise_giris"], p["ad_soyad"]))
            row = cur.fetchone()
            if row:
                pid = row[0]
            else:
                cur.execute("""INSERT INTO personel (ad_soyad, tc_no, ise_giris, dogum_tarihi) VALUES (%(ad_soyad)s,%(tc_no)s,%(ise_giris)s,%(dogum_tarihi)s)
                               RETURNING id""", p)
                pid = cur.fetchone()[0]
                n_p += 1
            # Aynı gün aynı süreli birden fazla kayıt olabilir: tekrar çalıştırmada yalnız eksik olanlar eklenir
            sayac: dict = {}
            for t, g in izinler.get(k, []):
                sayac[(t, g)] = sayac.get((t, g), 0) + 1
            for (t, g), adet in sayac.items():
                cur.execute("SELECT count(*) FROM izin WHERE personel_id=%s AND baslangic=%s AND gun=%s AND tur='yillik'", (pid, t, g))
                for _ in range(adet - cur.fetchone()[0]):
                    cur.execute("""INSERT INTO izin (personel_id, tur, baslangic, gun, durum, kaynak, talep_eden, mudur_onaylayan)
                                   VALUES (%s,'yillik',%s,%s,'onaylandi','Excel aktarımı','Excel aktarımı','Excel aktarımı')""", (pid, t, g))
                    n_i += 1
        con.commit()
    print(f"Personel: {len(personeller)} (yeni {n_p}), izin kaydı: {n_i} eklendi.")
    if okunamayan:
        print("Tarihi okunamayan kayıtlar (aktarılmadı):", "; ".join(okunamayan))
    if eslesmeyen:
        print("Personel listesinde bulunamayan adlar (aktarılmadı):", ", ".join(sorted(eslesmeyen)))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    calistir(sys.argv[1], "--sifirla" in sys.argv)
