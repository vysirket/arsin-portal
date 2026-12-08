"""Access (data.mdb) → PostgreSQL aktarımı.

Kullanım:  python -m app.access_import /yol/data.mdb [--sifirla]

- mdbtools (mdb-export) gerektirir.
- Aynı unvanla birden çok satır olan firmalar tek firmada birleştirilir, her satır bir parsel olur.
- Metin olarak tutulan sayılar (3.343,62) sayıya çevrilir.
- Portal şifreleri düz metin olarak taşınmaz; bcrypt ile özetlenir.
"""
from __future__ import annotations

import csv
import io
import os
import re
import subprocess
import sys
from collections import OrderedDict
from datetime import date, datetime

import bcrypt
import psycopg

from .db import DATABASE_URL

ENV = dict(os.environ, LANG="C.UTF-8", LC_ALL="C.UTF-8")


def tablo_oku(mdb: str, ad: str) -> list[dict]:
    out = subprocess.run(["mdb-export", "-D", "%Y-%m-%d", mdb, ad], capture_output=True, env=ENV, check=True)
    return list(csv.DictReader(io.StringIO(out.stdout.decode("utf-8"))))


def s(v) -> str | None:
    if v is None:
        return None
    v = str(v).replace("\r\n", "\n").strip()
    return v or None if v not in ("-", "0") else None


def s0(v) -> str | None:
    """Boş değilse metin; '0' değerini korur."""
    if v is None:
        return None
    v = str(v).strip()
    return v or None


def b(v) -> bool:
    return str(v).strip() in ("1", "-1", "True", "true")


def sayi(v):
    """'3.343,62' / '2645,55' / '1,20' / '% 66,85' → float"""
    if v is None:
        return None
    t = re.sub(r"[^\d,.\-]", "", str(v))
    if not t or t in ("-", ".", ","):
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1 or re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        return float(t)
    except ValueError:
        return None


def tam(v):
    x = sayi(v)
    return int(x) if x is not None else None


def tarih(v):
    v = s(v)
    if not v:
        return None
    for f in ("%Y-%m-%d", "%m/%d/%y %H:%M:%S", "%d.%m.%Y"):
        try:
            d = datetime.strptime(v[:19], f).date()
            return d if date(1950, 1, 1) <= d <= date(2100, 1, 1) else None
        except ValueError:
            pass
    return None


def anahtar(unvan: str) -> str:
    u = unvan.upper().replace("\n", " ")
    u = re.sub(r"[\s\-]*\d+[\s\-]*$", "", u.strip())
    return re.sub(r"[\s.]+", "", u)


SEKTOR_DUZELT = {"FabrikasyonMetal": "Fabrikasyon Metal", "Başkayerde": "Başka Yerde"}


def sektor_ad(v):
    v = s(v)
    if not v:
        return None
    for a, y in SEKTOR_DUZELT.items():
        v = v.replace(a, y)
    m = re.match(r"(\d+)\s*(.*)", v)
    kod, ad = (m.group(1), m.group(2)) if m else (None, v)
    ad = ad.strip()
    # "Gıda ürünleri İmalatı" ile "Gıda Ürünleri İmalatı" aynı
    ad = " ".join(w if w.lower() in ("ve", "ile") else w[:1].upper() + w[1:] for w in ad.split())
    return kod, ad


def durum(r) -> str:
    if b(r["Üretimi durdu"]):
        return "durdu"
    if b(r["Üretime Geçmiş Firmalar"]):
        return "uretimde"
    if b(r["İnşaat Aşamasında"]):
        return "insaat"
    if b(r["Proje safhasında"]):
        return "proje"
    return "belirsiz"


def ilk(rows, key, f=s):
    for r in rows:
        x = f(r[key])
        if x not in (None, ""):
            return x
    return None


def calistir(mdb: str, sifirla: bool) -> None:
    firmalar = tablo_oku(mdb, "KARADENİZ BÖLGESİ FİRMALARI")
    gruplar: "OrderedDict[str, list[dict]]" = OrderedDict()
    for r in sorted(firmalar, key=lambda r: int(r["Firma Sira No"] or 0)):
        gruplar.setdefault(anahtar(r["Firma Adi"]), []).append(r)

    with psycopg.connect(DATABASE_URL) as con, con.cursor() as cur:
        here = os.path.dirname(__file__)
        if sifirla:
            # Firma kimlikleri yeniden üretileceği için sözleşmelerin firma bağlantısı kaldırılır (sözleşme verisi korunur)
            cur.execute("DO $$ BEGIN IF to_regclass('sozlesme') IS NOT NULL THEN UPDATE sozlesme SET firma_id=NULL; END IF; END $$")
            cur.execute("DROP TABLE IF EXISTS firma_yillik, degisiklik_kaydi, egitim, rehber, kisi, kurum, parsel, yetkili, firma, sektor CASCADE")
        cur.execute(open(os.path.join(here, "schema.sql"), encoding="utf-8").read())

        sektor_ids: dict[str, int] = {}

        def sektor_id(v):
            x = sektor_ad(v)
            if not x:
                return None
            kod, ad = x
            if ad not in sektor_ids:
                cur.execute("INSERT INTO sektor (nace, ad) VALUES (%s,%s) ON CONFLICT (ad) DO UPDATE SET nace=EXCLUDED.nace RETURNING id", (kod, ad))
                sektor_ids[ad] = cur.fetchone()[0]
            return sektor_ids[ad]

        n_firma = n_parsel = n_birlesen = 0
        for _, rows in gruplar.items():
            r0 = rows[0]
            unvan = re.sub(r"[\s\-]*\d+[\s\-]*$", "", s(r0["Firma Adi"]).replace("\n", " ")).strip()
            birlesen = None
            if len(rows) > 1:
                n_birlesen += 1
                birlesen = "; ".join(f"Sıra {r['Firma Sira No']}: {s(r['Firma Adi'])}" for r in rows)
            # firma durumu: üretimde olan satır varsa üretimde
            durumlar = [durum(r) for r in rows]
            d = next((x for x in ("uretimde", "insaat", "proje", "durdu") if x in durumlar), "belirsiz")
            sifre = ilk(rows, "şifre")
            vals = dict(
                eski_sira_no=tam(r0["Firma Sira No"]),
                kisa_ad=ilk(rows, "Firmalar"),
                unvan=unvan,
                durum=d,
                sektor_id=sektor_id(ilk(rows, "Sektorler")),
                uretim_konusu=ilk(rows, "Üretim konusu"),
                adres1=ilk(rows, "Adres1"), adres2=ilk(rows, "Adres2"), sehir=ilk(rows, "Şehir"),
                posta_kodu=ilk(rows, "Posta kodu"), ulke=ilk(rows, "Ülke"),
                telefon1=ilk(rows, "Telefon1"), telefon2=ilk(rows, "Telefon2"), fax=ilk(rows, "Fax"),
                eposta=ilk(rows, "E-Posta"), web=ilk(rows, "WEB://http:"),
                vergi_dairesi=ilk(rows, "Vergi Dairesi"), vergi_no=ilk(rows, "Vergi Dairesi No"),
                kurulus=ilk(rows, "Kuruluş Yılı"),
                calisan_sayisi=ilk(rows, "Çalışan Sayısı", lambda v: tam(v) or None),
                kadin_calisan=ilk(rows, "İstihdam_kadın", lambda v: tam(s0(v))),
                universite_mezunu=ilk(rows, "Üniversite Mezunu Sayısı", lambda v: tam(s0(v))),
                engelli_calisan=ilk(rows, "Engelli Çalışan Sayısı", lambda v: tam(s0(v))),
                kalite_belgesi_var=any(b(r["Kalite Güvence Belgesi"]) for r in rows),
                kalite_belgeleri=ilk(rows, "Sahip olduğu kalite güvence belgeleri"),
                uretim_kapasitesi=ilk(rows, "Üretim Kapasitesi"),
                kapasite_kullanim=ilk(rows, "Kapasite kullanım oranı"),
                ihracat_ulkeler=ilk(rows, "İhracat Yapılan Ülkeler"),
                ihracat_tutari_usd=ilk(rows, "İhracat Miktarı", lambda v: sayi(v) or None),
                ihrac_mallar=ilk(rows, "İhraç Edilen Mallar"),
                ithalat_ulkeler=ilk(rows, "İthalat Yapılan Ülkeler"),
                ithalat_tutari=ilk(rows, "İthalat Miktarı"),
                ithal_mallar=ilk(rows, "İhtal Edilen Mallar"),
                makine_ithalat_ulkeler=ilk(rows, "Makine İthalatı Yapılan Ülkeler"),
                elektrik_abone_no=ilk(rows, "Elektrik Abone Numarası"),
                su_abone_no=ilk(rows, "Su Abone Numarası"),
                dogalgaz_abone_no=ilk(rows, "Doğalgaz Abone Numarası"),
                isyeri_ruhsati=any(b(r["İsyeri Ruhsatı"]) for r in rows),
                yapi_ruhsati=any(b(r["Yapı Ruhsatı"]) for r in rows),
                yapi_kullanma_izni=any(b(r["Yapı Izin"]) for r in rows),
                baglanti_izni=any(b(r["Baglanti izin"]) for r in rows),
                yapi_kayit_belgesi=any(b(r["Yapı Kayıt belgesi"]) for r in rows),
                imara_aykiri=any(b(r["imara aykiri"]) for r in rows),
                on_aritma_gerekli=any(b(r["On aritma"]) for r in rows),
                kaldirim_isgali=any(b(r["Kaldiim"]) for r in rows),
                kuyu_suyu=any(b(r["Kuyu Suyu"]) for r in rows),
                yesil_alan_kiralik=any(b(r["Yeşil Alan"]) for r in rows),
                cevre_danismani=ilk(rows, "Çevre Danışman Firma İsmi"),
                cevre_danismani_var=any(b(r["Çevre Danışmanı"]) for r in rows) or bool(ilk(rows, "Çevre Danışman Firma İsmi")),
                geri_donusum_var=any(b(r["Geri Dönüşüm Firması"]) for r in rows) or bool(ilk(rows, "Geri Dönüşüm Firma İsmi")),
                ithalat_tutari_usd=ilk(rows, "İthalat Miktarı", lambda v: sayi(v) or None),
                geri_donusum_firmasi=ilk(rows, "Geri Dönüşüm Firma İsmi"),
                guncel_borc=ilk(rows, "guncel_borc", sayi),
                talep_gorusme_notu="\n\n".join(x for x in OrderedDict.fromkeys(s(r["Notlar"]) for r in rows) if x) or None,
                not_="\n\n".join(x for x in OrderedDict.fromkeys(s(r["Not"]) for r in rows) if x) or None,
                son_gorusme=max((tarih(r["Son görüşme"]) for r in rows if tarih(r["Son görüşme"])), default=None),
                son_guncelleme=max((tarih(r["Son Güncelleme"]) for r in rows if tarih(r["Son Güncelleme"])), default=None),
                portal_kullanici=ilk(rows, "kullanıcı adı"),
                portal_parola_hash=bcrypt.hashpw(sifre.encode(), bcrypt.gensalt()).decode() if sifre else None,
                birlesen_kayitlar=birlesen,
                guncelleyen="Access aktarımı",
            )
            cols = ", ".join(vals)
            cur.execute(f"INSERT INTO firma ({cols}) VALUES ({', '.join(['%s'] * len(vals))}) RETURNING id", list(vals.values()))
            fid = cur.fetchone()[0]
            n_firma += 1
            # Access'teki istihdam/dış ticaret değerleri, son güncellendiği yılın verisi olarak saklanır
            if any(vals[k] is not None for k in ("calisan_sayisi", "kadin_calisan", "universite_mezunu", "engelli_calisan", "ihracat_tutari_usd", "ithalat_tutari_usd")):
                yil = (vals["son_guncelleme"] or date.today()).year
                cur.execute("""INSERT INTO firma_yillik (firma_id, yil, calisan_sayisi, kadin_calisan, universite_mezunu, engelli_calisan,
                               ihracat_tutari_usd, ithalat_tutari_usd, kapasite_kullanim, kaynak, guncelleyen)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'Access aktarımı','Access aktarımı')""",
                            (fid, yil, vals["calisan_sayisi"], vals["kadin_calisan"], vals["universite_mezunu"], vals["engelli_calisan"],
                             vals["ihracat_tutari_usd"], vals["ithalat_tutari_usd"], vals["kapasite_kullanim"]))

            yetkililer = OrderedDict()
            for r in rows:
                for k in ("Yetkili kişisi", "Yetkili Kişisi2", "Yetkili Kişisi3"):
                    for ad in re.split(r"\n", r[k] or ""):
                        ad = s(ad)
                        if ad:
                            yetkililer.setdefault(re.sub(r"\s+", " ", ad.upper()), re.sub(r"\s+", " ", ad))
            for i, ad in enumerate(yetkililer.values(), 1):
                cur.execute("INSERT INTO yetkili (firma_id, ad_soyad, sira) VALUES (%s,%s,%s)", (fid, ad, i))

            gorulen = set()
            for r in rows:
                p = (s(r["Ada"]), s(r["Parsel"]), s(r["Pafta"]))
                alan = sayi(r["firma_alanı"])
                if not any(p) and not alan:
                    continue
                if (p, alan) in gorulen:
                    continue
                gorulen.add((p, alan))
                # Access formu yıllık borcu alan × m² fiyat olarak hesaplıyor; tablodaki eski değerler güncel değil
                fiyat = sayi(r["birim_fiyat"])
                if alan and fiyat:
                    yillik = round(alan * fiyat, 2)
                    aylik = round(yillik / 12, 2)
                else:
                    yillik, aylik = sayi(r["Yıllık_borc"]) or None, sayi(r["aylık_borc"]) or None
                cur.execute(
                    """INSERT INTO parsel (firma_id, ada, parsel, pafta, adres_kodu, alan_m2, kapali_alan_m2, kullanim,
                       kiralayan, tapu_alindi, m2_birim_fiyat, yillik_borc, aylik_borc)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (fid, *p, s(r["Adreskodu"]), alan, sayi(r["Firma Kapalı Alanı"]),
                     "kiraci" if b(r["Kiracı"]) and not b(r["Mal Sahibi"]) else "malik",
                     s(r["Kiralayan"]), b(r["Tapu alan firmalar"]), fiyat, yillik, aylik))
                n_parsel += 1

        # Kurumlar
        n_kurum = 0
        for tablo, tur, adk in [("OSBler", "OSB", "Organize Sanayi Bölgesi Adı"),
                                ("OSBler1", "OSB", "Organize Sanayi Bölgesi Adı"),
                                ("Teşvikli_OSB", "Teşvikli OSB", "Organize Sanayi Bölgesi Adı"),
                                ("SANAYİOD", "Sanayi ve Ticaret Odası", "Sanayi ve Ticaret Odası Adı"),
                                ("devletkurumları", "Devlet Kurumu", "Kurum Adı"),
                                ("baglantilifirmalar", "Bağlantılı Firma", "Firma Adı")]:
            gorulen = set()
            for r in tablo_oku(mdb, tablo):
                ad = s(r[adk])
                if not ad or (tur, ad.upper()) in gorulen:
                    continue
                gorulen.add((tur, ad.upper()))
                cur.execute("""INSERT INTO kurum (tur, ad, yetkili, telefon1, telefon2, fax, eposta, web, adres, sehir, posta_kodu, aciklama)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                            (tur, ad, s(r["Yetkili Kişisi"]), s(r["Telefon 1"]), s(r["Telefon 2"]), s(r["Fax"]),
                             s(r["E - Mail"]), s(r["Web http://"]), s(r["Adres"]), s(r["Şehir"]), s(r["Posta Kodu"]),
                             s(r.get("Açıklama"))))
                n_kurum += 1

        # Kişiler (gruplarla)
        kisiler: "OrderedDict[str, dict]" = OrderedDict()
        for tablo, grup in [("PROTOKOL_LİSTE", "Protokol (Trabzon)"), ("arsin-protokol", "Protokol (Arsin)"),
                            ("arsin-protokol2", "Protokol (Arsin)"), ("basın", "Basın"),
                            ("Yönetim Kurulu", "Yönetim Kurulu"), ("Yönetim Kurulu Asıl", "Yönetim Kurulu (Asıl)"),
                            ("HUZUR HAKLARI", "Huzur Hakkı")]:
            for r in tablo_oku(mdb, tablo):
                ad = s(r["Kişi İsmi"])
                if not ad:
                    continue
                k = re.sub(r"\s+", " ", ad.upper())
                kayit = kisiler.setdefault(k, dict(ad_soyad=ad, unvan=None, kurum=None, adres=None, sehir=None, gruplar=[]))
                kayit["unvan"] = kayit["unvan"] or s(r.get("Ünvan"))
                kayit["kurum"] = kayit["kurum"] or s(r.get("Osb Ünvan"))
                kayit["adres"] = kayit["adres"] or s(r.get("Adres"))
                kayit["sehir"] = kayit["sehir"] or s(r.get("Şehir"))
                if grup not in kayit["gruplar"]:
                    kayit["gruplar"].append(grup)
        for k in kisiler.values():
            cur.execute("INSERT INTO kisi (ad_soyad, unvan, kurum, adres, sehir, gruplar) VALUES (%(ad_soyad)s,%(unvan)s,%(kurum)s,%(adres)s,%(sehir)s,%(gruplar)s)", k)

        for r in tablo_oku(mdb, "TELEFONLAR"):
            if not (s(r["Firma Adı"]) or s(r["Kişi adı"])):
                continue
            cur.execute("""INSERT INTO rehber (firma_adi, kisi_adi, telefon1, telefon2, telefon3, fax1, fax2, eposta, web, not_)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (s(r["Firma Adı"]), s(r["Kişi adı"]), s(r["Telefon1"]), s(r["Telefon2"]), s(r["Telefon3"]),
                         s(r["Fax1"]), s(r["Fax2"]), s(r["E-posta"]), s(r["Web http://"]), s(r["Not"])))

        for r in tablo_oku(mdb, "egitim"):
            egiticiler = ", ".join(x for x in (s(r["Egitici adı1"]), s(r["egitici adı2"]), s(r["egitici adı3"])) if x)
            tel = ", ".join(x for x in (s(r["tel1"]), s(r["tel2"]), s(r["tel3"])) if x)
            cur.execute("""INSERT INTO egitim (kayit_tarihi, baslangic, bitis, firma_adi, konu, katilimci_sayisi, egiticiler, telefonlar, eposta, aciklama)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (tarih(r["Tarih"]), tarih(r["egitim baslangic"]), tarih(r["egitim bitis"]), s(r["Firma Adı"]),
                         s(r["egitimin konusu"]), tam(r["katılımcı sayısı"]), egiticiler or None, tel or None,
                         s(r["e-mail"]) or s(r["e-mal"]), s(r["aciklama"])))
        con.commit()

    print(f"Access satırı: {len(firmalar)} → firma: {n_firma} (birleştirilen: {n_birlesen}), parsel: {n_parsel}, "
          f"kurum: {n_kurum}, kişi: {len(kisiler)}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    calistir(sys.argv[1], "--sifirla" in sys.argv)
