"""Sözleşme takibi: bedel kalemleri, artışlar, ödeme planı, ödeme kapatma/yeniden açma, belgeler."""
from __future__ import annotations

import os
from collections import defaultdict
from datetime import date, datetime
from urllib.parse import quote

from jinja2 import Undefined
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import hatirlatma, kur as kurmod
from . import sozlesme_hesap as sh
from .db import pool, q, q1
from .idari import BELGE_DIZINI, belge_kaydet, belgeler, sayi_, tarih_, u_, yetki
from .main import excel, sayfa, tpl

router = APIRouter()

TARAF_TURU = {"tedarikci": "Tedarikçi / hizmet alımı", "kurum": "Kurum / kamu", "firma": "OSB firması"}
BELGE_TURU = {"sozlesme": "Sözleşme (taranmış)", "ek": "Ek protokol / zeyilname", "teminat": "Teminat mektubu", "diger": "Diğer"}
tpl.env.globals.update(DOVIZLI=sh.DOVIZLI, SONRADAN=sh.SONRADAN, PARA_BIRIMI=sh.PARA_BIRIMI, TARAF_TURU=TARAF_TURU, KALEM_TURU=sh.KALEM_TURU, KALEM_PERIYOT=sh.KALEM_PERIYOT,
                       ARTIS_TURU=sh.ARTIS_TURU, ODEME_SEKLI=sh.ODEME_SEKLI, BELGE_TURU=BELGE_TURU)
def _tl(v):
    if v is None or isinstance(v, Undefined) or v == "":
        return ""
    return f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


tpl.env.filters["tl"] = _tl


def metin(f, k):
    return (f.get(k) or "").strip() or None


# ---------- hesap / plan ----------
def gercek_artislar(con, kalem_id: int) -> dict:
    return {r["tarih"]: r for r in con.execute("SELECT * FROM sozlesme_artis WHERE kalem_id=%s", (kalem_id,)).fetchall()}


def plan_olustur(con, sid: int, gecmis_odendi: bool = False, kim: str = "") -> int:
    """Ödenmemiş plan satırlarını silip her kalem için yeniden üretir. Ödenmiş ve elle girilmiş satırlara dokunmaz."""
    s = con.execute("SELECT * FROM sozlesme WHERE id=%s", (sid,)).fetchone()
    con.execute("DELETE FROM sozlesme_odeme WHERE sozlesme_id=%s AND plan AND NOT odendi", (sid,))
    sayac = 0
    for k in con.execute("SELECT * FROM sozlesme_kalem WHERE sozlesme_id=%s ORDER BY sira, id", (sid,)).fetchall():
        mevcut = {r["v"] for r in con.execute("SELECT coalesce(plan_vade, vade) AS v FROM sozlesme_odeme WHERE kalem_id=%s", (k["id"],)).fetchall()}
        gercek = gercek_artislar(con, k["id"])
        tarihler = sh.vade_tarihleri(k, s["bitis"])
        pb = k["para_birimi"] or s["para_birimi"]
        for i, t in enumerate(tarihler, 1):
            if t in mevcut:
                continue
            tutar, tahmini = sh.tutar_hesapla(k, t, gercek)
            gecmis = gecmis_odendi and t < date.today()
            aciklama = k["ad"] + (f" {i}/{len(tarihler)}" if len(tarihler) > 1 else "")
            oid = con.execute("""INSERT INTO sozlesme_odeme (sozlesme_id, kalem_id, para_birimi, vade, plan_vade, tutar, aciklama, plan, tahmini, odendi,
                                 odeme_tarihi, odenen_tutar, kapatan, kapatma_zamani)
                                 VALUES (%s,%s,%s,%s,%s,%s,%s,true,%s,%s,%s,%s,%s,%s) RETURNING id""",
                              (sid, k["id"], pb, t, t, tutar, aciklama, tahmini, gecmis, t if gecmis else None, tutar if gecmis else None,
                               kim if gecmis else None, datetime.now() if gecmis else None)).fetchone()["id"]
            if gecmis:
                odeme_log(con, oid, kim, "Geçmiş ödeme olarak kapatıldı", "Sözleşme sisteme girilirken; fatura bilgisi girilmedi")
            sayac += 1
    return sayac


def odeme_log(con, oid: int, kim: str, islem: str, detay: str | None = None):
    con.execute("INSERT INTO sozlesme_odeme_hareket (odeme_id, kullanici, islem, detay) VALUES (%s,%s,%s,%s)", (oid, kim, islem, detay or None))


def sozlesme_durum(s: dict) -> tuple[str, str]:
    if s["durum"] != "aktif":
        return ("Feshedildi" if s["durum"] == "feshedildi" else "Tamamlandı"), "kapali"
    if s["bitis"] and s["bitis"] < date.today():
        return ("Süresi doldu" + (" (otomatik yenilenir)" if s["otomatik_yenileme"] else "")), ("uyari" if s["otomatik_yenileme"] else "kotu")
    if s["bitis"] and (s["bitis"] - date.today()).days <= s["hatirlatma_gun"]:
        return f"{(s['bitis'] - date.today()).days} gün kaldı", "uyari"
    return "Aktif", "iyi"


def kalemleri_hazirla(con, sid: int) -> list[dict]:
    rows = con.execute("SELECT * FROM sozlesme_kalem WHERE sozlesme_id=%s ORDER BY sira, id", (sid,)).fetchall()
    for k in rows:
        g = gercek_artislar(con, k["id"])
        k["guncel"], k["guncel_tahmini"] = sh.tutar_hesapla(k, date.today(), g)
        k["artis_metni"] = sh.artis_aciklama(k)
        k["sonraki_artis"] = sh.sonraki_artis(k)
        k["bekleyen"] = sh.bekleyen_endeks(k, g)
        k["artislar"] = sorted(g.values(), key=lambda r: r["tarih"])
        k["artis_tarihleri"] = sh.artis_tarihleri(k, date.today().replace(year=date.today().year + 1))
    return rows


# ---------- liste ----------
def sozlesme_listesi(params: dict):
    w, a = ["true"], []
    if params.get("ara"):
        t = f"%{params['ara'].strip()}%"
        w.append("(s.karsi_taraf ILIKE %s OR coalesce(s.hizmet_turu,'') ILIKE %s OR coalesce(s.konu,'') ILIKE %s OR coalesce(s.sozlesme_no,'') ILIKE %s)")
        a += [t] * 4
    if params.get("tur") in TARAF_TURU:
        w.append("s.taraf_turu=%s"); a.append(params["tur"])
    d = params.get("durum") or "aktif"
    if d == "aktif":
        w.append("s.durum='aktif'")
    elif d == "yaklasan":
        w.append("s.durum='aktif' AND s.bitis IS NOT NULL AND s.bitis - current_date <= s.hatirlatma_gun")
    elif d == "geciken":
        w.append("EXISTS (SELECT 1 FROM sozlesme_odeme o WHERE o.sozlesme_id=s.id AND NOT o.odendi AND o.vade < current_date)")
    elif d == "kapali":
        w.append("s.durum<>'aktif'")
    rows = q(f"""SELECT s.*,
                   (SELECT min(vade) FROM sozlesme_odeme o WHERE o.sozlesme_id=s.id AND NOT o.odendi) sonraki_vade,
                   (SELECT tutar FROM sozlesme_odeme o WHERE o.sozlesme_id=s.id AND NOT o.odendi ORDER BY vade LIMIT 1) sonraki_tutar,
                   (SELECT count(*) FROM sozlesme_odeme o WHERE o.sozlesme_id=s.id AND NOT o.odendi AND o.vade < current_date) geciken,
                   (SELECT coalesce(sum(coalesce(odenen_tutar, tutar)),0) FROM sozlesme_odeme o WHERE o.sozlesme_id=s.id AND o.odendi
                      AND coalesce(o.para_birimi, s.para_birimi)=s.para_birimi) odenen,
                   (SELECT coalesce(sum(tutar),0) FROM sozlesme_odeme o WHERE o.sozlesme_id=s.id AND NOT o.odendi
                      AND coalesce(o.para_birimi, s.para_birimi)=s.para_birimi) kalan,
                   (SELECT coalesce(o.para_birimi, s.para_birimi) FROM sozlesme_odeme o WHERE o.sozlesme_id=s.id AND NOT o.odendi ORDER BY vade LIMIT 1) sonraki_pb,
                   (SELECT count(*) FROM belge b WHERE b.tablo='sozlesme' AND b.kayit_id=s.id) belge_sayisi
                 FROM sozlesme s WHERE {' AND '.join(w)} ORDER BY s.bitis NULLS LAST, s.karsi_taraf""", a)
    kalem = defaultdict(list)
    if rows:
        for k in q("SELECT * FROM sozlesme_kalem WHERE sozlesme_id = ANY(%s) ORDER BY sira, id", ([r["id"] for r in rows],)):
            kalem[k["sozlesme_id"]].append(k)
    for r in rows:
        r["durum_ad"], r["durum_sinif"] = sozlesme_durum(r)
        r["kalemler"] = kalem[r["id"]]
        r["kalem_ozet"] = "; ".join(f"{k['ad']} ({sh.KALEM_PERIYOT[k['periyot']].lower()}"
                                    + (f", {sh.artis_aciklama(k).lower()}" if k["artis_turu"] != "yok" else "") + ")" for k in r["kalemler"])
    return rows


@router.get("/sozlesmeler", response_class=HTMLResponse)
def sozlesmeler(request: Request):
    yetki(request, "sozlesme")
    params = dict(request.query_params)
    with pool.connection() as con:
        h = hatirlatma.ozet(con)
    aktif = {"yaklasan": "soz_yaklasan", "geciken": "soz_geciken", "kapali": "soz_kapali"}.get(params.get("durum"), "sozlesmeler")
    return sayfa(request, "sozlesmeler.html", rows=sozlesme_listesi(params), f=params, h=h, aktif=aktif)


@router.get("/sozlesmeler/excel")
def sozlesmeler_excel(request: Request):
    yetki(request, "sozlesme")
    rows = sozlesme_listesi(dict(request.query_params))
    for r in rows:
        r["taraf"] = TARAF_TURU[r["taraf_turu"]]
    kol = [("karsi_taraf", "Kurum / Firma", 34), ("taraf", "Tür", 20), ("hizmet_turu", "Hizmet Türü", 24), ("sozlesme_no", "Sözleşme No", 14),
           ("baslangic", "Başlangıç", 12), ("bitis", "Bitiş", 12), ("bedel", "Sözleşme Bedeli", 16), ("para_birimi", "PB", 5),
           ("kalem_ozet", "Bedel Kalemleri", 46), ("odenen", "Ödenen", 14), ("kalan", "Kalan (planlı)", 14),
           ("sonraki_vade", "Sonraki Vade", 12), ("sonraki_tutar", "Sonraki Tutar", 14), ("geciken", "Geciken Ödeme", 12),
           ("durum_ad", "Durum", 18), ("sorumlu", "Sorumlu", 18)]
    return excel("Sözleşmeler", kol, rows, "arsin-osb-sozlesmeler.xlsx")


# ---------- detay ----------
@router.get("/sozlesmeler/yeni", response_class=HTMLResponse)
def sozlesme_yeni(request: Request):
    yetki(request, "sozlesme")
    s = {"taraf_turu": "tedarikci", "para_birimi": "TL", "hatirlatma_gun": 30, "durum": "aktif", "odeme_yonu": "odeme"}
    return sayfa(request, "sozlesme_duzenle.html", s=s, kalemler=[], firmalar=q("SELECT id, unvan FROM firma ORDER BY unvan"), aktif="soz_yeni")


@router.get("/sozlesmeler/{sid}", response_class=HTMLResponse)
def sozlesme_detay(request: Request, sid: int):
    yetki(request, "sozlesme")
    s = q1("SELECT s.*, f.unvan AS firma_unvan FROM sozlesme s LEFT JOIN firma f ON f.id=s.firma_id WHERE s.id=%s", (sid,))
    if not s:
        raise HTTPException(404, "Sözleşme bulunamadı.")
    s["durum_ad"], s["durum_sinif"] = sozlesme_durum(s)
    with pool.connection() as con:
        kalemler = kalemleri_hazirla(con, sid)
    odemeler = q("""SELECT o.*, (o.vade - current_date) AS kalan, k.ad AS kalem_ad FROM sozlesme_odeme o
                    LEFT JOIN sozlesme_kalem k ON k.id=o.kalem_id WHERE o.sozlesme_id=%s ORDER BY o.vade, k.sira, o.id""", (sid,))
    ids = [o["id"] for o in odemeler]
    hareket, dosya = defaultdict(list), defaultdict(list)
    if ids:
        for h in q("SELECT * FROM sozlesme_odeme_hareket WHERE odeme_id = ANY(%s) ORDER BY zaman", (ids,)):
            hareket[h["odeme_id"]].append(h)
        for b in q("SELECT * FROM belge WHERE tablo='sozlesme_odeme' AND kayit_id = ANY(%s) ORDER BY yukleme", (ids,)):
            dosya[b["kayit_id"]].append(b)
    # Para birimine göre toplamlar (dövizli kalemler ayrı gösterilir); dövizli ödemelerin TL karşılığı ayrıca toplanır
    top = defaultdict(lambda: {"odenen": 0.0, "kalan": 0.0, "geciken": 0.0})
    odenen_tl = 0.0
    kalem_top = defaultdict(lambda: {"odenen": 0.0, "kalan": 0.0})
    for o in odemeler:
        o["hareketler"], o["dosyalar"] = hareket[o["id"]], dosya[o["id"]]
        o["pb"] = o["para_birimi"] or s["para_birimi"]
        t = top[o["pb"]]
        if o["odendi"]:
            v = float(o["odenen_tutar"] if o["odenen_tutar"] is not None else (o["tutar"] or 0))
            t["odenen"] += v; kalem_top[o["kalem_id"]]["odenen"] += v
            if o["pb"] != "TL" and o["odenen_tl"] is not None:
                odenen_tl += float(o["odenen_tl"])
        else:
            v = float(o["tutar"] or 0)
            t["kalan"] += v; kalem_top[o["kalem_id"]]["kalan"] += v
            if o["kalan"] < 0:
                t["geciken"] += v
    if not top:
        top[s["para_birimi"]]
    top = dict(sorted(top.items(), key=lambda x: (x[0] != s["para_birimi"], x[0])))
    for k in kalemler:
        k.update(kalem_top[k["id"]])
    yil = request.query_params.get("yil")
    yillar = sorted({o["vade"].year for o in odemeler})
    goster = [o for o in odemeler if not yil or str(o["vade"].year) == yil]
    return sayfa(request, "sozlesme_detay.html", s=s, kalemler=kalemler, odemeler=goster, tum_odeme=len(odemeler), yillar=yillar, yil=yil,
                 top=top, odenen_tl=odenen_tl, belgeler=belgeler("sozlesme", sid), bugun=date.today(), aktif="sozlesmeler",
                 hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


@router.get("/sozlesmeler/{sid}/duzenle", response_class=HTMLResponse)
def sozlesme_duzenle(request: Request, sid: int):
    yetki(request, "sozlesme")
    s = q1("SELECT * FROM sozlesme WHERE id=%s", (sid,))
    if not s:
        raise HTTPException(404)
    kalemler = q("SELECT * FROM sozlesme_kalem WHERE sozlesme_id=%s ORDER BY sira, id", (sid,))
    return sayfa(request, "sozlesme_duzenle.html", s=s, kalemler=kalemler, firmalar=q("SELECT id, unvan FROM firma ORDER BY unvan"), aktif="sozlesmeler")


@router.post("/sozlesmeler/kaydet")
async def sozlesme_kaydet(request: Request):
    yetki(request, "sozlesme")
    f = await request.form()
    kim = u_(request)["ad_soyad"]
    sid = int(f["id"]) if f.get("id") else None
    v = dict(taraf_turu=f.get("taraf_turu") if f.get("taraf_turu") in TARAF_TURU else "tedarikci",
             firma_id=int(f["firma_id"]) if f.get("firma_id") and f.get("taraf_turu") == "firma" else None,
             karsi_taraf=metin(f, "karsi_taraf"), hizmet_turu=metin(f, "hizmet_turu"), konu=metin(f, "konu"), sozlesme_no=metin(f, "sozlesme_no"),
             baslangic=tarih_(f.get("baslangic")), bitis=tarih_(f.get("bitis")), otomatik_yenileme=f.get("otomatik_yenileme") == "on",
             bedel=sayi_(f.get("bedel")), para_birimi=f.get("para_birimi") or "TL", kdv_dahil=f.get("kdv_dahil") == "on",
             odeme_yonu=f.get("odeme_yonu") if f.get("odeme_yonu") in ("odeme", "tahsilat") else "odeme",
             teminat_tutari=sayi_(f.get("teminat_tutari")), teminat_iade=f.get("teminat_iade") == "on", sorumlu=metin(f, "sorumlu"),
             hatirlatma_gun=int(f.get("hatirlatma_gun") or 30),
             durum=f.get("durum") if f.get("durum") in ("aktif", "feshedildi", "tamamlandi") else "aktif",
             notlar=metin(f, "notlar"), guncelleyen=kim)
    if v["firma_id"] and not v["karsi_taraf"]:
        v["karsi_taraf"] = (q1("SELECT unvan FROM firma WHERE id=%s", (v["firma_id"],)) or {}).get("unvan")
    if not v["karsi_taraf"]:
        return RedirectResponse((f"/sozlesmeler/{sid}/duzenle" if sid else "/sozlesmeler/yeni"), 303)

    # Kalem satırları (formda dizi olarak gelir)
    alan = lambda ad: f.getlist(f"k_{ad}")  # noqa: E731
    kalemler = []
    for i, ad in enumerate(alan("ad")):
        tutar = sayi_(alan("tutar")[i])
        if not ad.strip() and tutar is None:
            continue
        ilk = tarih_(alan("ilk_vade")[i]) or v["baslangic"] or date.today()
        artis_turu = alan("artis_turu")[i] if alan("artis_turu")[i] in sh.ARTIS_TURU else "yok"
        gun = (alan("odeme_gunu")[i] or "").strip()
        kalemler.append(dict(
            id=int(alan("id")[i]) if alan("id")[i] else None, sira=i, ad=ad.strip() or sh.KALEM_TURU.get(alan("tur")[i], "Bedel"),
            tur=alan("tur")[i] if alan("tur")[i] in sh.KALEM_TURU else "diger", tutar=tutar or 0,
            periyot=alan("periyot")[i] if alan("periyot")[i] in sh.KALEM_PERIYOT else "tek", ilk_vade=ilk,
            son_vade=tarih_(alan("son_vade")[i]), odeme_gunu=int(gun) if gun.isdigit() and 1 <= int(gun) <= 31 else None,
            artis_turu=artis_turu, artis_degeri=sayi_(alan("artis_degeri")[i]) if artis_turu != "yok" else None,
            artis_ek=sayi_(alan("artis_ek")[i]) if artis_turu in sh.ENDEKSLI else None,
            artis_tarihi=tarih_(alan("artis_tarihi")[i]) if artis_turu != "yok" else None,
            para_birimi=alan("para_birimi")[i] if alan("para_birimi")[i] in sh.PARA_BIRIMI else None,
            artis_baz_kur=sayi_(alan("baz_kur")[i]) if artis_turu in sh.DOVIZLI else None))

    with pool.connection() as con:
        if sid:
            con.execute(f"UPDATE sozlesme SET {', '.join(f'{k}=%s' for k in v)} WHERE id=%s", [*v.values(), sid])
        else:
            sid = con.execute(f"INSERT INTO sozlesme ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING id", list(v.values())).fetchone()["id"]
        tutulan = [k["id"] for k in kalemler if k["id"]]
        # Kaldırılan kalemler: ödenmemiş plan satırları silinir, ödenmişler kalır (kalem bağlantısı boşalır)
        con.execute("DELETE FROM sozlesme_odeme WHERE sozlesme_id=%s AND NOT odendi AND plan AND kalem_id IS NOT NULL AND NOT (kalem_id = ANY(%s))", (sid, tutulan))
        con.execute("DELETE FROM sozlesme_kalem WHERE sozlesme_id=%s AND NOT (id = ANY(%s))", (sid, tutulan))
        for k in kalemler:
            kid = k.pop("id")
            if kid:
                con.execute(f"UPDATE sozlesme_kalem SET {', '.join(f'{a}=%s' for a in k)} WHERE id=%s AND sozlesme_id=%s", [*k.values(), kid, sid])
            else:
                con.execute(f"INSERT INTO sozlesme_kalem (sozlesme_id, {', '.join(k)}) VALUES (%s, {', '.join(['%s'] * len(k))})", [sid, *k.values()])
        n = plan_olustur(con, sid, f.get("gecmis_odendi") == "on", kim)
    # Taranmış sözleşme / ek belgeler
    hatalar = []
    for dosya in f.getlist("dosyalar"):
        if getattr(dosya, "filename", None):
            h = belge_kaydet("sozlesme", sid, dosya, metin(f, "belge_aciklama"), kim, f.get("belge_turu") or "sozlesme")
            if h:
                hatalar.append(f"{dosya.filename}: {h}")
    mesaj = "Kaydedildi." + (f" Ödeme planı güncellendi ({n} satır)." if n else "")
    if hatalar:
        return RedirectResponse(f"/sozlesmeler/{sid}?tamam=" + quote(mesaj) + "&hata=" + quote(" ".join(hatalar)), 303)
    return RedirectResponse(f"/sozlesmeler/{sid}?tamam=" + quote(mesaj), 303)


@router.post("/sozlesmeler/{sid}/plan")
async def sozlesme_plan(request: Request, sid: int):
    yetki(request, "sozlesme")
    f = await request.form()
    with pool.connection() as con:
        n = plan_olustur(con, sid, f.get("gecmis_odendi") == "on", u_(request)["ad_soyad"])
    return RedirectResponse(f"/sozlesmeler/{sid}?tamam=" + quote(f"Ödeme planı yenilendi ({n} satır eklendi).") + "#odemeler", 303)


@router.post("/sozlesmeler/{sid}/sil")
def sozlesme_sil(request: Request, sid: int):
    yetki(request, "yonetici")
    for b in belgeler("sozlesme", sid) + q("""SELECT b.* FROM belge b JOIN sozlesme_odeme o ON o.id=b.kayit_id
                                             WHERE b.tablo='sozlesme_odeme' AND o.sozlesme_id=%s""", (sid,)):
        tam = os.path.join(BELGE_DIZINI, b["yol"])
        if os.path.exists(tam):
            os.remove(tam)
    with pool.connection() as con:
        con.execute("DELETE FROM belge WHERE tablo='sozlesme_odeme' AND kayit_id IN (SELECT id FROM sozlesme_odeme WHERE sozlesme_id=%s)", (sid,))
        con.execute("DELETE FROM belge WHERE tablo='sozlesme' AND kayit_id=%s", (sid,))
        con.execute("DELETE FROM sozlesme WHERE id=%s", (sid,))
    return RedirectResponse("/sozlesmeler", 303)


@router.post("/sozlesmeler/{sid}/belge")
async def sozlesme_belge(request: Request, sid: int):
    yetki(request, "sozlesme")
    f = await request.form()
    hatalar, n = [], 0
    for dosya in f.getlist("dosyalar"):
        if getattr(dosya, "filename", None):
            h = belge_kaydet("sozlesme", sid, dosya, metin(f, "aciklama"), u_(request)["ad_soyad"], f.get("tur") or "sozlesme")
            hatalar.append(f"{dosya.filename}: {h}") if h else None
            n += 0 if h else 1
    if hatalar:
        return RedirectResponse(f"/sozlesmeler/{sid}?hata=" + quote(" ".join(hatalar)) + "#belgeler", 303)
    return RedirectResponse(f"/sozlesmeler/{sid}?tamam=" + quote(f"{n} belge yüklendi.") + "#belgeler", 303)


# ---------- artış ----------
def doviz_yeniden(con, k: dict):
    """Dövize endeksli kalemde girilmiş kurlardan oranları baştan hesaplar (bir kur düzeltilirse sonrakiler de düzelir)."""
    rows = con.execute("SELECT id, kur FROM sozlesme_artis WHERE kalem_id=%s AND kur IS NOT NULL ORDER BY tarih", (k["id"],)).fetchall()
    for aid, oran, acik in sh.doviz_zinciri(k["artis_baz_kur"], rows):
        con.execute("UPDATE sozlesme_artis SET oran=%s, tutar=NULL, aciklama=%s || coalesce(' · ' || not_, '') WHERE id=%s", (oran, acik, aid))


@router.post("/sozlesme-kalem/{kid}/artis")
async def kalem_artis(request: Request, kid: int):
    """Bir artış tarihi için gerçekleşen oranı / kuru / tutarı kaydeder ve ödenmemiş taksitleri yeniden hesaplar.
    Plan dışı (elle) artış için herhangi bir tarih girilebilir."""
    yetki(request, "sozlesme")
    f = await request.form()
    k = q1("SELECT * FROM sozlesme_kalem WHERE id=%s", (kid,))
    if not k:
        raise HTTPException(404)
    t, deger = tarih_(f.get("tarih")), sayi_(f.get("deger"))
    if not t or deger is None:
        return RedirectResponse(f"/sozlesmeler/{k['sozlesme_id']}?hata=" + quote("Artış tarihi ve değeri gerekli.") + "#kalemler", 303)
    kim, not_ = u_(request)["ad_soyad"], metin(f, "aciklama")
    tip = f.get("tip") or "oran"
    oran = tutar = kur = None
    if tip == "kur" and k["artis_turu"] in sh.DOVIZLI:
        kur, acik = deger, "kur"
    elif tip == "tutar":
        tutar, acik = deger, f"+{deger:g} tutar artışı"
    elif tip == "endeks" and k["artis_turu"] in sh.ENDEKSLI:
        ek = float(k["artis_ek"] or 0)
        oran = deger + ek
        acik = f"{sh.ARTIS_TURU[k['artis_turu']]} %{deger:g}" + (f" + {ek:g} puan" if ek else "") + f" = %{oran:g}"
    else:
        oran, acik = deger, f"%{deger:g} artış (elle)"
    acik = acik.replace(".", ",") + (f" · {not_}" if not_ and not kur else "")
    with pool.connection() as con:
        con.execute("""INSERT INTO sozlesme_artis (kalem_id, tarih, oran, tutar, kur, aciklama, not_, kullanici) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (kalem_id, tarih) DO UPDATE SET oran=EXCLUDED.oran, tutar=EXCLUDED.tutar, kur=EXCLUDED.kur,
                       aciklama=EXCLUDED.aciklama, not_=EXCLUDED.not_, kullanici=EXCLUDED.kullanici, zaman=now()""",
                    (kid, t, oran, tutar, kur, acik, not_, kim))
        if k["artis_turu"] in sh.DOVIZLI:
            doviz_yeniden(con, k)
        plan_olustur(con, k["sozlesme_id"], False, kim)
    return RedirectResponse(f"/sozlesmeler/{k['sozlesme_id']}?tamam=" + quote(f"{k['ad']}: {t.strftime('%d.%m.%Y')} artışı kaydedildi, ödenmemiş taksitler güncellendi.") + "#kalemler", 303)


@router.get("/kur")
def kur_getir(request: Request, pb: str = "USD", tarih: str = ""):
    """TCMB döviz satış kuru (JSON). Sunucu TCMB'ye ulaşamazsa kur elle girilir."""
    yetki(request, "sozlesme")
    r = kurmod.tcmb_kur(pb, tarih_(tarih) or date.today())
    if not r:
        return JSONResponse({"hata": "TCMB kuruna ulaşılamadı, kuru elle girin."}, status_code=404)
    return JSONResponse({"kur": r[0], "tarih": r[1].isoformat()})


@router.post("/sozlesme-artis/{aid}/sil")
def artis_sil(request: Request, aid: int):
    yetki(request, "sozlesme")
    r = q1("SELECT a.*, k.sozlesme_id FROM sozlesme_artis a JOIN sozlesme_kalem k ON k.id=a.kalem_id WHERE a.id=%s", (aid,))
    if not r:
        raise HTTPException(404)
    with pool.connection() as con:
        con.execute("DELETE FROM sozlesme_artis WHERE id=%s", (aid,))
        k = con.execute("SELECT * FROM sozlesme_kalem WHERE id=%s", (r["kalem_id"],)).fetchone()
        if k["artis_turu"] in sh.DOVIZLI:
            doviz_yeniden(con, k)
        plan_olustur(con, r["sozlesme_id"], False, u_(request)["ad_soyad"])
    return RedirectResponse(f"/sozlesmeler/{r['sozlesme_id']}#kalemler", 303)


# ---------- ödemeler ----------
def odeme_getir(oid: int) -> dict:
    o = q1("SELECT * FROM sozlesme_odeme WHERE id=%s", (oid,))
    if not o:
        raise HTTPException(404)
    return o


def odeme_ozet(d: dict) -> str:
    parca = [f"Tarih {d['odeme_tarihi'].strftime('%d.%m.%Y')}" if d.get("odeme_tarihi") else None,
             f"Tutar {d['odenen_tutar']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if d.get("odenen_tutar") is not None else None,
             f"Fatura {d['fatura_no']}" if d.get("fatura_no") else None,
             f"Fatura tarihi {d['fatura_tarihi'].strftime('%d.%m.%Y')}" if d.get("fatura_tarihi") else None,
             f"Kur {d['kur']}" if d.get("kur") else None, f"TL karşılığı {d['odenen_tl']}" if d.get("odenen_tl") is not None else None,
             sh.ODEME_SEKLI.get(d.get("odeme_sekli") or "", None), f"Dekont {d['dekont_no']}" if d.get("dekont_no") else None]
    return " · ".join(p for p in parca if p)


def odeme_bilgisi(f, varsayilan_tutar) -> dict:
    return dict(odeme_tarihi=tarih_(f.get("odeme_tarihi")) or date.today(),
                odenen_tutar=sayi_(f.get("odenen_tutar")) if sayi_(f.get("odenen_tutar")) is not None else varsayilan_tutar,
                fatura_no=metin(f, "fatura_no"), fatura_tarihi=tarih_(f.get("fatura_tarihi")),
                odeme_sekli=f.get("odeme_sekli") if f.get("odeme_sekli") in sh.ODEME_SEKLI else None, dekont_no=metin(f, "dekont_no"),
                kur=sayi_(f.get("kur")), odenen_tl=sayi_(f.get("odenen_tl")))


async def _dosya_ekle(f, oid: int, kim: str) -> str | None:
    d = f.get("dosya")
    if d is not None and getattr(d, "filename", None):
        return belge_kaydet("sozlesme_odeme", oid, d, metin(f, "dosya_aciklama") or "Fatura / dekont", kim, "fatura")
    return None


@router.post("/sozlesmeler/{sid}/odeme")
async def odeme_ekle(request: Request, sid: int):
    """Elle ödeme satırı: planda olmayan ödeme ya da geçmişte yapılmış ödemenin kaydı."""
    yetki(request, "sozlesme")
    f = await request.form()
    vade = tarih_(f.get("vade"))
    if not vade:
        return RedirectResponse(f"/sozlesmeler/{sid}?hata=" + quote("Vade tarihi gerekli.") + "#odemeler", 303)
    kim = u_(request)["ad_soyad"]
    kalem_id = int(f["kalem_id"]) if f.get("kalem_id") else None
    tutar = sayi_(f.get("tutar"))
    with pool.connection() as con:
        pb = f.get("para_birimi") if f.get("para_birimi") in sh.PARA_BIRIMI else None
        if not pb:
            r = con.execute("""SELECT coalesce(k.para_birimi, s.para_birimi) AS pb FROM sozlesme s LEFT JOIN sozlesme_kalem k ON k.id=%s
                               WHERE s.id=%s""", (kalem_id, sid)).fetchone()
            pb = r["pb"] if r else "TL"
        oid = con.execute("INSERT INTO sozlesme_odeme (sozlesme_id, kalem_id, para_birimi, vade, tutar, aciklama) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                          (sid, kalem_id, pb, vade, tutar, metin(f, "aciklama"))).fetchone()["id"]
        odeme_log(con, oid, kim, "Ödeme satırı eklendi")
        if f.get("odendi") == "on":
            b = odeme_bilgisi(f, tutar)
            con.execute(f"UPDATE sozlesme_odeme SET odendi=true, kapatan=%s, kapatma_zamani=now(), {', '.join(f'{k}=%s' for k in b)} WHERE id=%s",
                        [kim, *b.values(), oid])
            odeme_log(con, oid, kim, "Ödendi olarak kapatıldı", odeme_ozet(b))
    hata = await _dosya_ekle(f, oid, kim)
    return RedirectResponse(f"/sozlesmeler/{sid}?" + (f"hata={quote(hata)}" if hata else "tamam=" + quote("Ödeme satırı eklendi.")) + "#odemeler", 303)


@router.post("/sozlesme-odeme/{oid}/kapat")
async def odeme_kapat(request: Request, oid: int):
    yetki(request, "sozlesme")
    o = odeme_getir(oid)
    f = await request.form()
    kim = u_(request)["ad_soyad"]
    b = odeme_bilgisi(f, o["tutar"])
    with pool.connection() as con:
        ilk = not o["odendi"]
        con.execute(f"UPDATE sozlesme_odeme SET odendi=true, {', '.join(f'{k}=%s' for k in b)}"
                    + (", kapatan=%s, kapatma_zamani=now()" if ilk else "") + " WHERE id=%s",
                    [*b.values(), *([kim] if ilk else []), oid])
        odeme_log(con, oid, kim, "Ödendi olarak kapatıldı" if ilk else "Ödeme bilgileri düzeltildi", odeme_ozet(b) + (f" · {metin(f, 'not')}" if metin(f, "not") else ""))
    hata = await _dosya_ekle(f, oid, kim)
    return RedirectResponse(f"/sozlesmeler/{o['sozlesme_id']}?" + (f"hata={quote(hata)}" if hata else "tamam=" + quote("Ödeme kaydedildi.")) + f"#o{oid}", 303)


@router.post("/sozlesme-odeme/{oid}/ac")
async def odeme_ac(request: Request, oid: int):
    """Kapatılmış ödemeyi yeniden açar; eski ödeme bilgileri işlem geçmişinde saklanır."""
    yetki(request, "sozlesme")
    o = odeme_getir(oid)
    f = await request.form()
    neden = metin(f, "neden")
    if not neden:
        return RedirectResponse(f"/sozlesmeler/{o['sozlesme_id']}?hata=" + quote("Yeniden açma nedeni yazılmalı.") + f"#o{oid}", 303)
    kim = u_(request)["ad_soyad"]
    with pool.connection() as con:
        con.execute("""UPDATE sozlesme_odeme SET odendi=false, odeme_tarihi=NULL, odenen_tutar=NULL, fatura_no=NULL, fatura_tarihi=NULL,
                       odeme_sekli=NULL, kur=NULL, odenen_tl=NULL, dekont_no=NULL, kapatan=NULL, kapatma_zamani=NULL WHERE id=%s""", (oid,))
        odeme_log(con, oid, kim, "Yeniden açıldı", f"Neden: {neden} · Önceki kayıt: {odeme_ozet(o) or '—'}")
    return RedirectResponse(f"/sozlesmeler/{o['sozlesme_id']}?tamam=" + quote("Ödeme yeniden açıldı.") + f"#o{oid}", 303)


@router.post("/sozlesme-odeme/{oid}/duzenle")
async def odeme_duzenle(request: Request, oid: int):
    """Vade / planlanan tutar / açıklama düzeltmesi. Elle düzeltilen satır plan yenilemesinde korunur."""
    yetki(request, "sozlesme")
    o = odeme_getir(oid)
    f = await request.form()
    vade, tutar = tarih_(f.get("vade")) or o["vade"], sayi_(f.get("tutar"))
    with pool.connection() as con:
        con.execute("UPDATE sozlesme_odeme SET plan_vade=coalesce(plan_vade, vade), vade=%s, tutar=%s, aciklama=%s, plan=false, tahmini=false WHERE id=%s",
                    (vade, tutar if tutar is not None else o["tutar"], metin(f, "aciklama"), oid))
        degisen = [x for x in (f"vade {o['vade']:%d.%m.%Y} → {vade:%d.%m.%Y}" if vade != o["vade"] else None,
                               f"tutar {o['tutar']} → {tutar}" if tutar is not None and float(tutar) != float(o["tutar"] or 0) else None) if x]
        odeme_log(con, oid, u_(request)["ad_soyad"], "Satır düzenlendi", ", ".join(degisen) or None)
    return RedirectResponse(f"/sozlesmeler/{o['sozlesme_id']}#o{oid}", 303)


@router.post("/sozlesme-odeme/{oid}/sil")
def odeme_sil(request: Request, oid: int):
    o = odeme_getir(oid)
    yetki(request, "yonetici" if o["odendi"] else "sozlesme")  # ödenmiş kaydı yalnız yönetici silebilir
    for b in q("SELECT * FROM belge WHERE tablo='sozlesme_odeme' AND kayit_id=%s", (oid,)):
        tam = os.path.join(BELGE_DIZINI, b["yol"])
        if os.path.exists(tam):
            os.remove(tam)
    with pool.connection() as con:
        con.execute("DELETE FROM belge WHERE tablo='sozlesme_odeme' AND kayit_id=%s", (oid,))
        con.execute("DELETE FROM sozlesme_odeme WHERE id=%s", (oid,))
    return RedirectResponse(f"/sozlesmeler/{o['sozlesme_id']}#odemeler", 303)
