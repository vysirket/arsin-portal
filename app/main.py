"""Arsin OSB Yatırımcı Portalı — web uygulaması (v1)."""
from __future__ import annotations

import io
import os
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo
from decimal import Decimal
from urllib.parse import urlencode

import bcrypt
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from starlette.middleware.sessions import SessionMiddleware

from . import guvenlik, yardim
from .db import pool, q, q1

HERE = os.path.dirname(__file__)
app = FastAPI(title="Arsin OSB Yatırımcı Portalı", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")
tpl = Jinja2Templates(directory=os.path.join(HERE, "templates"))

DURUMLAR = {"uretimde": "Üretimde", "insaat": "İnşaat", "proje": "Proje", "durdu": "Üretimi durdu", "belirsiz": "Belirtilmemiş"}
IZINLER = [
    ("isyeri_ruhsati", "İşyeri açma ve çalışma ruhsatı"),
    ("yapi_ruhsati", "Yapı ruhsatı"),
    ("yapi_kullanma_izni", "Yapı kullanma izin belgesi"),
    ("baglanti_izni", "Bağlantı kalite kontrol izin belgesi"),
    ("yapi_kayit_belgesi", "Yapı kayıt belgesi"),
]
UYARILAR = [
    ("imara_aykiri", "İmara aykırı yapılaşma"),
    ("on_aritma_gerekli", "Ön arıtma gerekli"),
    ("kaldirim_isgali", "Kaldırıma malzeme bırakıyor"),
    ("kuyu_suyu", "Kuyu suyu kullanıyor"),
    ("yesil_alan_kiralik", "Yeşil alan kiralıyor"),
]


def tr_sayi(v, ondalik=0):
    if v is None or v == "":
        return ""
    v = float(v)
    s = f"{v:,.{ondalik}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def tr_tarih(v):
    return v.strftime("%d.%m.%Y") if isinstance(v, date) else (v or "")


def guzel_adim(maks, bolme=4):
    """Eksen için yuvarlak adım (1, 2, 2.5, 5 × 10^n)."""
    import math
    if not maks or maks <= 0:
        return 1
    ham = maks / bolme
    us = 10 ** math.floor(math.log10(ham))
    for c in (1, 2, 2.5, 5, 10):
        if c * us >= ham:
            return c * us
    return 10 * us


def tr_kisa(v):
    """Eksen etiketi: 1.500 → 1,5 B; 2.000.000 → 2 Mn."""
    if v is None:
        return ""
    v = float(v)
    for bolen, ek in ((1e9, " Mr"), (1e6, " Mn")):
        if abs(v) >= bolen:
            x = v / bolen
            return (f"{x:.1f}".rstrip("0").rstrip(".")).replace(".", ",") + ek
    return tr_sayi(v)


tpl.env.filters["kisa"] = tr_kisa
TR_SAAT = ZoneInfo("Europe/Istanbul")


def tr_zaman(v):
    """Veritabanındaki UTC zamanı Türkiye saatiyle gösterir."""
    if isinstance(v, datetime):
        return (v.astimezone(TR_SAAT) if v.tzinfo else v).strftime("%d.%m.%Y %H:%M")
    return tr_tarih(v)


tpl.env.filters["zaman"] = tr_zaman
# Statik dosya sürümü: her yeni sürümde tarayıcı eski CSS'i önbellekten kullanmasın
_STATIK = os.path.join(os.path.dirname(__file__), "static")
tpl.env.globals["sv"] = str(int(max(os.path.getmtime(os.path.join(_STATIK, f)) for f in os.listdir(_STATIK) if f.endswith(".css"))))
tpl.env.filters["zip_"] = lambda a, b: list(zip(a, [float(x) if x is not None else None for x in b]))
tpl.env.globals["guzel_adim"] = guzel_adim
tpl.env.filters["sayi"] = tr_sayi
tpl.env.filters["tarih"] = tr_tarih
tpl.env.globals.update(DURUMLAR=DURUMLAR, IZINLER=IZINLER, UYARILAR=UYARILAR)


@app.on_event("startup")
def _baslat():
    pool.open()


def kullanici(request: Request):
    return request.session.get("kullanici")


def yetkiler(u: dict | None) -> dict:
    """Kullanıcının menü ve işlem yetkileri."""
    if not u:
        return {}
    adm = u["rol"] == "yonetici"
    pid = u.get("personel_id")
    sorumlu = bool(pid and q1("SELECT 1 AS x FROM personel WHERE birim_sorumlusu_id=%s AND aktif LIMIT 1", (pid,)))
    asistan = adm or u.get("izin_rol") in ("asistan", "mudur")
    return {
        "yonetici": adm,
        "portal": u["rol"] != "calisan",
        "portal_yaz": u["rol"] in ("yonetici", "personel"),
        "izinlerim": bool(pid),
        "birim_onay": sorumlu,
        "asistan": asistan,
        "mudur": adm or u.get("izin_rol") == "mudur",
        "sekreterya": adm or u.get("izin_rol") == "asistan",
        "izin_onay": sorumlu or asistan,
        "personel": asistan,
        "sozlesme": adm or bool(u.get("sozlesme_yetki")),
    }


def sayfa(request: Request, ad: str, **ctx):
    ctx.setdefault("aktif", ad.split("/")[0].replace(".html", ""))
    u, y = getattr(request.state, "u", None), getattr(request.state, "yetki", {})
    anahtar = ad.rsplit("/", 1)[-1].replace(".html", "")
    if anahtar in yardim.YARDIM:
        ctx.setdefault("yardim_anahtar", anahtar)
    try:
        ctx.setdefault("onay_sayi", idari.onay_sayilari(u, y))
        ctx.setdefault("bildirimler", idari.bildirimlerim(u))
    except Exception:  # menü rozetleri hiçbir sayfayı bozmasın
        ctx.setdefault("onay_sayi", {}); ctx.setdefault("bildirimler", [])
    return tpl.TemplateResponse(request, ad, {"kullanici": kullanici(request), "yetki": y, "u": u, **ctx})


PORTAL_YOLLARI = ("/firmalar", "/parseller", "/rehber", "/raporlar", "/etiketler", "/istatistik", "/egitimler", "/veri-kontrol")


@app.middleware("http")
async def giris_kontrol(request: Request, call_next):
    yol = request.url.path
    if yol.startswith("/static") or yol in ("/giris", "/giris/kod.png", "/saglik"):
        return await call_next(request)
    oturum = request.session.get("kullanici")
    u = q1("SELECT * FROM kullanici WHERE kullanici_adi=%s AND aktif", (oturum["kullanici_adi"],)) if oturum else None
    if not u:
        request.session.clear()
        return RedirectResponse("/giris", 303)
    request.state.u = u
    request.state.yetki = y = yetkiler(u)
    if u["parola_degistir"] and yol not in ("/parola", "/cikis"):
        return RedirectResponse("/parola", 303)
    portal_yolu = yol == "/" or yol.startswith(PORTAL_YOLLARI)
    if portal_yolu and not y["portal"]:
        return RedirectResponse("/izinlerim" if y["izinlerim"] else "/parola", 303)
    if portal_yolu and request.method == "POST" and not y["portal_yaz"]:
        return HTMLResponse("Bu işlem için yetkiniz yok (salt okunur kullanıcı).", status_code=403)
    return await call_next(request)


# Oturum katmanı en dışta olmalı (giriş kontrolü request.session'a erişir)
app.add_middleware(SessionMiddleware, secret_key=os.environ.get("SESSION_SECRET", "gelistirme-anahtari"),
                   session_cookie="arsin_oturum", same_site="lax", https_only=os.environ.get("HTTPS_ONLY") == "1")


@app.get("/saglik")
def saglik():
    q1("SELECT 1 AS ok")
    return {"durum": "ok"}


# ---------- giriş ----------
def _giris_sayfa(request: Request, hata=None, kadi="", status=200):
    return tpl.TemplateResponse(request, "giris.html", {"hata": hata, "kadi": kadi, "t": int(time.time() * 1000)}, status_code=status)


@app.get("/giris", response_class=HTMLResponse)
def giris_form(request: Request):
    return _giris_sayfa(request)


@app.get("/giris/kod.png")
def giris_kod(request: Request):
    kod = guvenlik.yeni_kod(request.session)
    return Response(guvenlik.kod_png(kod), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/giris")
def giris(request: Request, kullanici_adi: str = Form(...), parola: str = Form(...), dogrulama: str = Form(""), robot: str = Form("")):
    kadi = kullanici_adi.strip().lower()
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")).split(",")[0].strip()
    anahtarlar = (f"ip:{ip}", f"k:{kadi}")
    kalan = guvenlik.kilitli(*anahtarlar)
    if kalan:
        return _giris_sayfa(request, f"Çok sayıda hatalı deneme. {kalan // 60 + 1} dakika sonra tekrar deneyin.", kadi, 429)
    dogrulama_acik = os.environ.get("GIRIS_DOGRULAMA", "1") != "0"   # yalnız yerel otomatik testler için kapatılabilir
    if dogrulama_acik and (robot != "on" or not guvenlik.kod_dogru(request.session, dogrulama)):
        guvenlik.hata_kaydet(*anahtarlar)
        return _giris_sayfa(request, "Doğrulama kodu hatalı ya da süresi doldu. Yeni kodu yazın.", kadi, 400)
    u = q1("SELECT * FROM kullanici WHERE kullanici_adi=%s AND aktif", (kadi,))
    if not u or not bcrypt.checkpw(parola.encode(), u["parola_hash"].encode()):
        guvenlik.hata_kaydet(*anahtarlar)
        return _giris_sayfa(request, "Kullanıcı adı veya parola hatalı.", kadi, 401)
    guvenlik.basarili(*anahtarlar)
    request.session.clear()
    request.session["kullanici"] = {"ad": u["ad_soyad"], "kullanici_adi": u["kullanici_adi"], "rol": u["rol"]}
    if u["parola_degistir"]:
        return RedirectResponse("/parola", 303)
    return RedirectResponse("/" if u["rol"] != "calisan" else "/izinlerim", 303)


@app.get("/parola", response_class=HTMLResponse)
def parola_form(request: Request):
    return sayfa(request, "parola.html", hata=None, tamam=None, aktif="parola")


@app.post("/parola")
def parola_degistir(request: Request, eski: str = Form(""), yeni: str = Form(...), yeni2: str = Form(...)):
    u = request.state.u
    hata = None
    if not u["parola_degistir"] and not bcrypt.checkpw(eski.encode(), u["parola_hash"].encode()):
        hata = "Mevcut parola hatalı."
    elif len(yeni) < 10:
        hata = "Yeni parola en az 10 karakter olmalı."
    elif yeni != yeni2:
        hata = "Yeni parolalar aynı değil."
    if hata:
        return sayfa(request, "parola.html", hata=hata, tamam=None, aktif="parola")
    with pool.connection() as con:
        con.execute("UPDATE kullanici SET parola_hash=%s, parola_degistir=false WHERE id=%s",
                    (bcrypt.hashpw(yeni.encode(), bcrypt.gensalt()).decode(), u["id"]))
    request.state.u = {**u, "parola_degistir": False}
    return sayfa(request, "parola.html", hata=None, tamam="Parolanız değiştirildi.", aktif="parola")


@app.get("/cikis")
def cikis(request: Request):
    request.session.clear()
    return RedirectResponse("/giris", 303)


# ---------- özet ----------
@app.get("/", response_class=HTMLResponse)
def ozet(request: Request):
    k = q1("""SELECT count(*) firma,
                     count(*) FILTER (WHERE durum='uretimde') uretimde,
                     count(*) FILTER (WHERE durum IN ('proje','insaat')) yatirimda,
                     count(*) FILTER (WHERE durum='durdu') durdu,
                     coalesce(sum(calisan_sayisi),0) calisan,
                     coalesce(sum(kadin_calisan),0) kadin,
                     coalesce(sum(ihracat_tutari_usd),0) ihracat
              FROM firma""")
    p = q1("""SELECT count(*) parsel, coalesce(sum(alan_m2),0) alan, coalesce(sum(kapali_alan_m2),0) kapali,
                     count(*) FILTER (WHERE kullanim='kiraci') kiraci,
                     count(*) FILTER (WHERE tapu_alindi) tapu
              FROM parsel""")
    durumlar = q("SELECT durum, count(*) n FROM firma GROUP BY durum ORDER BY n DESC")
    sektorler = q("""SELECT s.id, coalesce(s.nace||' – ','')||s.ad ad, count(f.id) n, coalesce(sum(f.calisan_sayisi),0) calisan
                     FROM sektor s JOIN firma f ON f.sektor_id=s.id GROUP BY s.id ORDER BY n DESC, ad""")
    eksik = q1("""SELECT count(*) FILTER (WHERE durum='uretimde' AND NOT isyeri_ruhsati) ruhsatsiz,
                         count(*) FILTER (WHERE imara_aykiri) imar,
                         count(*) FILTER (WHERE son_guncelleme IS NULL OR son_guncelleme < now() - interval '2 years') eski
                  FROM firma""")
    son = q("SELECT id, unvan, guncelleme, guncelleyen FROM firma ORDER BY guncelleme DESC LIMIT 6")
    io_ = idari.idari_ozet(request.state.yetki, request.state.u)
    return sayfa(request, "ozet.html", k=k, p=p, durumlar=durumlar, sektorler=sektorler, eksik=eksik, son=son, io=io_)


# ---------- firmalar ----------
def firma_filtre(params) -> tuple[str, list]:
    w, a = ["true"], []
    if params.get("ara"):
        w.append("(f.unvan ILIKE %s OR f.kisa_ad ILIKE %s OR f.uretim_konusu ILIKE %s OR EXISTS "
                 "(SELECT 1 FROM yetkili y WHERE y.firma_id=f.id AND y.ad_soyad ILIKE %s) OR EXISTS "
                 "(SELECT 1 FROM parsel p WHERE p.firma_id=f.id AND (p.ada||'/'||p.parsel) ILIKE %s))")
        t = f"%{params['ara'].strip()}%"
        a += [t] * 5
    if params.get("durum"):
        w.append("f.durum=%s"); a.append(params["durum"])
    if params.get("sektor"):
        w.append("f.sektor_id=%s"); a.append(int(params["sektor"]))
    if params.get("kullanim"):
        w.append("EXISTS (SELECT 1 FROM parsel p WHERE p.firma_id=f.id AND p.kullanim=%s)"); a.append(params["kullanim"])
    eksik = params.get("eksik")
    if eksik in dict(IZINLER):
        w.append(f"NOT f.{eksik}")
    if eksik in dict(UYARILAR):
        w.append(f"f.{eksik}")
    if eksik == "eski":
        w.append("(f.son_guncelleme IS NULL OR f.son_guncelleme < now() - interval '2 years')")
    return " AND ".join(w), a


SIRALAR = {"unvan": "f.unvan", "calisan": "f.calisan_sayisi DESC NULLS LAST", "alan": "alan DESC NULLS LAST",
           "guncelleme": "f.son_guncelleme DESC NULLS LAST", "sira": "f.eski_sira_no"}


def firma_listesi(params):
    w, a = firma_filtre(params)
    sira = SIRALAR.get(params.get("sira") or "unvan", "f.unvan")
    return q(f"""SELECT f.*, s.ad sektor, s.nace,
                       (SELECT string_agg(y.ad_soyad, ', ' ORDER BY y.sira) FROM yetkili y WHERE y.firma_id=f.id) yetkililer,
                       (SELECT sum(alan_m2) FROM parsel p WHERE p.firma_id=f.id) alan,
                       (SELECT sum(kapali_alan_m2) FROM parsel p WHERE p.firma_id=f.id) kapali_alan,
                       (SELECT string_agg(coalesce(ada,'?')||'/'||coalesce(parsel,'?'), ', ') FROM parsel p WHERE p.firma_id=f.id) parseller,
                       (SELECT bool_or(kullanim='kiraci') FROM parsel p WHERE p.firma_id=f.id) kiraci
                FROM firma f LEFT JOIN sektor s ON s.id=f.sektor_id
                WHERE {w} ORDER BY {sira}, f.unvan""", a)


@app.get("/firmalar", response_class=HTMLResponse)
def firmalar(request: Request):
    params = dict(request.query_params)
    rows = firma_listesi(params)
    sektorler = q("SELECT id, coalesce(nace||' – ','')||ad ad FROM sektor ORDER BY nace NULLS LAST, ad")
    excel_url = "/firmalar.xlsx?" + urlencode({k: v for k, v in params.items() if v})
    return sayfa(request, "firmalar.html", rows=rows, f=params, sektorler=sektorler, excel_url=excel_url)


def excel(baslik: str, kolonlar: list[tuple[str, str, int]], rows: list[dict], dosya: str):
    wb = Workbook()
    ws = wb.active
    ws.title = baslik[:31]
    ws.append([k[1] for k in kolonlar])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E46")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for r in rows:
        satir = []
        for key, _, _ in kolonlar:
            v = r.get(key)
            if isinstance(v, Decimal):
                v = float(v)
            if isinstance(v, bool):
                v = "Evet" if v else ""
            if key == "durum":
                v = DURUMLAR.get(v, v)
            if isinstance(v, list):
                v = ", ".join(v)
            satir.append(v)
        ws.append(satir)
    for i, (_, _, w) in enumerate(kolonlar, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{dosya}"'})


FIRMA_KOLONLAR = [
    ("unvan", "Firma Unvanı", 45), ("kisa_ad", "Kısa Ad", 18), ("durum", "Durum", 14), ("sektor", "Sektör", 30),
    ("uretim_konusu", "Üretim Konusu", 40), ("yetkililer", "Yetkili(ler)", 28), ("telefon1", "Telefon", 16),
    ("eposta", "E-posta", 26), ("adres1", "Adres", 40), ("sehir", "Şehir", 14), ("parseller", "Ada/Parsel", 16),
    ("alan", "Arsa Alanı (m²)", 14), ("kapali_alan", "Kapalı Alan (m²)", 14), ("kiraci", "Kiracı", 8),
    ("calisan_sayisi", "Çalışan", 9), ("kadin_calisan", "Kadın", 8), ("universite_mezunu", "Üniv. Mezunu", 10),
    ("engelli_calisan", "Engelli", 8), ("ihracat_tutari_usd", "İhracat ($)", 14), ("ihracat_ulkeler", "İhracat Ülkeleri", 30),
    ("isyeri_ruhsati", "İşyeri Ruhsatı", 10), ("yapi_ruhsati", "Yapı Ruhsatı", 10), ("yapi_kullanma_izni", "Yapı Kullanma", 10),
    ("vergi_dairesi", "Vergi Dairesi", 16), ("vergi_no", "Vergi No", 14), ("elektrik_abone_no", "Elektrik Abone", 14),
    ("su_abone_no", "Su Abone", 12), ("son_guncelleme", "Son Güncelleme", 14),
]


@app.get("/firmalar.xlsx")
def firmalar_excel(request: Request):
    return excel("Firmalar", FIRMA_KOLONLAR, firma_listesi(dict(request.query_params)), "arsin-osb-firmalar.xlsx")


def firma_getir(fid: int):
    f = q1("SELECT f.*, s.ad sektor, s.nace FROM firma f LEFT JOIN sektor s ON s.id=f.sektor_id WHERE f.id=%s", (fid,))
    if not f:
        return None, [], [], []
    yetkililer = q("SELECT * FROM yetkili WHERE firma_id=%s ORDER BY sira", (fid,))
    parseller = q("SELECT * FROM parsel WHERE firma_id=%s ORDER BY ada, parsel", (fid,))
    gecmis = q("SELECT * FROM degisiklik_kaydi WHERE tablo='firma' AND kayit_id=%s ORDER BY zaman DESC LIMIT 30", (fid,))
    f["yillik"] = q("SELECT * FROM firma_yillik WHERE firma_id=%s ORDER BY yil", (fid,))
    return f, yetkililer, parseller, gecmis


@app.get("/firmalar/yeni", response_class=HTMLResponse)
def firma_yeni(request: Request):
    sektorler = q("SELECT id, coalesce(nace||' – ','')||ad ad FROM sektor ORDER BY nace NULLS LAST, ad")
    return sayfa(request, "firma_duzenle.html", f={"id": None, "durum": "belirsiz"}, yetkililer=[], sektorler=sektorler, aktif="firmalar")


@app.get("/firmalar/{fid}", response_class=HTMLResponse)
def firma_detay(request: Request, fid: int):
    f, yetkililer, parseller, gecmis = firma_getir(fid)
    if not f:
        return RedirectResponse("/firmalar", 303)
    return sayfa(request, "firma.html", f=f, yetkililer=yetkililer, parseller=parseller, gecmis=gecmis, aktif="firmalar")


@app.get("/firmalar/{fid}/duzenle", response_class=HTMLResponse)
def firma_duzenle_form(request: Request, fid: int):
    f, yetkililer, _, _ = firma_getir(fid)
    sektorler = q("SELECT id, coalesce(nace||' – ','')||ad ad FROM sektor ORDER BY nace NULLS LAST, ad")
    return sayfa(request, "firma_duzenle.html", f=f, yetkililer=yetkililer, sektorler=sektorler, aktif="firmalar")


METIN_ALANLAR = ["kisa_ad", "unvan", "durum", "uretim_konusu", "adres1", "adres2", "sehir", "posta_kodu", "ulke",
                 "telefon1", "telefon2", "fax", "eposta", "web", "vergi_dairesi", "vergi_no", "kurulus",
                 "kalite_belgeleri", "uretim_kapasitesi", "kapasite_kullanim", "ihracat_ulkeler", "ihrac_mallar",
                 "ithalat_ulkeler", "ithal_mallar", "makine_ithalat_ulkeler", "elektrik_abone_no",
                 "su_abone_no", "dogalgaz_abone_no", "cevre_danismani", "geri_donusum_firmasi", "talep_gorusme_notu", "not_",
                 "nace_kodu", "ticaret_sicil_no"]
TAM_ALANLAR = ["sektor_id", "calisan_sayisi", "kadin_calisan", "universite_mezunu", "engelli_calisan"]
ONDALIK_ALANLAR = ["ihracat_tutari_usd", "ithalat_tutari_usd", "guncel_borc"]
TARIH_ALANLAR = ["son_gorusme"]
BOOL_ALANLAR = [k for k, _ in IZINLER + UYARILAR] + ["kalite_belgesi_var", "cevre_danismani_var", "geri_donusum_var"]


def _sayi(v):
    v = (v or "").strip().replace(".", "").replace(",", ".")
    return float(v) if v else None


@app.post("/firmalar/kaydet")
async def firma_kaydet(request: Request):
    form = await request.form()
    fid = int(form["id"]) if form.get("id") else None
    yeni = {}
    for k in METIN_ALANLAR:
        yeni[k] = (form.get(k) or "").replace("\r\n", "\n").strip() or None
    for k in TAM_ALANLAR:
        v = (form.get(k) or "").strip()
        yeni[k] = int(v) if v else None
    for k in ONDALIK_ALANLAR:
        yeni[k] = _sayi(form.get(k))
    for k in TARIH_ALANLAR:
        yeni[k] = form.get(k) or None
    for k in BOOL_ALANLAR:
        yeni[k] = form.get(k) == "on"
    if not yeni["unvan"]:
        return RedirectResponse(f"/firmalar/{fid}/duzenle" if fid else "/firmalar/yeni", 303)
    kim = kullanici(request)["ad"]
    with pool.connection() as con:
        if fid:
            eski = con.execute("SELECT * FROM firma WHERE id=%s", (fid,)).fetchone()
            degisen = {k: v for k, v in yeni.items() if str(eski[k] if eski[k] is not None else "") != str(v if v is not None else "")
                       and not (isinstance(eski[k], (Decimal, float)) and v is not None and float(eski[k]) == float(v))}
            if degisen:
                sets = ", ".join(f"{k}=%s" for k in degisen)
                con.execute(f"UPDATE firma SET {sets}, son_guncelleme=current_date, guncelleme=now(), guncelleyen=%s WHERE id=%s",
                            [*degisen.values(), kim, fid])
                for k, v in degisen.items():
                    con.execute("INSERT INTO degisiklik_kaydi (kullanici, tablo, kayit_id, alan, eski, yeni) VALUES (%s,'firma',%s,%s,%s,%s)",
                                (kim, fid, k, None if eski[k] is None else str(eski[k]), None if v is None else str(v)))
        else:
            cols = ", ".join(yeni)
            fid = con.execute(f"INSERT INTO firma ({cols}, son_guncelleme, guncelleyen) VALUES ({', '.join(['%s'] * len(yeni))}, current_date, %s) RETURNING id",
                              [*yeni.values(), kim]).fetchone()["id"]
        # yetkililer
        adlar = [a.strip() for a in form.getlist("yetkili_ad")]
        gorevler, teller, epostalar = form.getlist("yetkili_gorev"), form.getlist("yetkili_tel"), form.getlist("yetkili_eposta")
        con.execute("DELETE FROM yetkili WHERE firma_id=%s", (fid,))
        sira = 0
        for i, ad in enumerate(adlar):
            if ad:
                sira += 1
                con.execute("INSERT INTO yetkili (firma_id, ad_soyad, gorev, telefon, eposta, sira) VALUES (%s,%s,%s,%s,%s,%s)",
                            (fid, ad, gorevler[i].strip() or None, teller[i].strip() or None, epostalar[i].strip() or None, sira))
        # Bu yılın istihdam / dış ticaret değerleri yıllık geçmişe de yazılır
        yillik_kaydet(con, fid, date.today().year, yeni, "Firma kartı", kim)
    return RedirectResponse(f"/firmalar/{fid}?kaydedildi=1", 303)


YILLIK_ALANLAR = ["calisan_sayisi", "kadin_calisan", "universite_mezunu", "engelli_calisan",
                  "ihracat_tutari_usd", "ithalat_tutari_usd", "kapasite_kullanim"]


def yillik_kaydet(con, fid: int, yil: int, v: dict, kaynak: str, kim: str):
    if not any(v.get(k) not in (None, "") for k in YILLIK_ALANLAR):
        return
    con.execute(f"""INSERT INTO firma_yillik (firma_id, yil, {', '.join(YILLIK_ALANLAR)}, kaynak, guncelleyen)
                    VALUES (%s, %s, {', '.join(['%s'] * len(YILLIK_ALANLAR))}, %s, %s)
                    ON CONFLICT (firma_id, yil) DO UPDATE SET
                    {', '.join(f'{k}=EXCLUDED.{k}' for k in YILLIK_ALANLAR)}, kaynak=EXCLUDED.kaynak,
                    guncelleme=now(), guncelleyen=EXCLUDED.guncelleyen""",
                [fid, yil, *[v.get(k) for k in YILLIK_ALANLAR], kaynak, kim])


@app.post("/firmalar/{fid}/parsel")
async def parsel_kaydet(request: Request, fid: int):
    form = await request.form()
    pid = int(form["pid"]) if form.get("pid") else None
    v = dict(ada=form.get("ada") or None, parsel=form.get("parsel") or None, pafta=form.get("pafta") or None,
             adres_kodu=form.get("adres_kodu") or None, alan_m2=_sayi(form.get("alan_m2")),
             kapali_alan_m2=_sayi(form.get("kapali_alan_m2")), kullanim=form.get("kullanim") or "malik",
             kiralayan=form.get("kiralayan") or None, tapu_alindi=form.get("tapu_alindi") == "on",
             m2_birim_fiyat=_sayi(form.get("m2_birim_fiyat")), yillik_borc=_sayi(form.get("yillik_borc")),
             aylik_borc=_sayi(form.get("aylik_borc")))
    with pool.connection() as con:
        if pid:
            con.execute(f"UPDATE parsel SET {', '.join(f'{k}=%s' for k in v)} WHERE id=%s AND firma_id=%s", [*v.values(), pid, fid])
        else:
            con.execute(f"INSERT INTO parsel (firma_id, {', '.join(v)}) VALUES (%s, {', '.join(['%s'] * len(v))})", [fid, *v.values()])
        con.execute("UPDATE firma SET son_guncelleme=current_date, guncelleme=now(), guncelleyen=%s WHERE id=%s", (kullanici(request)["ad"], fid))
    return RedirectResponse(f"/firmalar/{fid}#parseller", 303)


@app.post("/firmalar/{fid}/parsel/{pid}/sil")
def parsel_sil(request: Request, fid: int, pid: int):
    with pool.connection() as con:
        con.execute("DELETE FROM parsel WHERE id=%s AND firma_id=%s", (pid, fid))
    return RedirectResponse(f"/firmalar/{fid}#parseller", 303)


# ---------- parseller ----------
def parsel_listesi(params):
    w, a = ["true"], []
    if params.get("ara"):
        t = f"%{params['ara'].strip()}%"
        w.append("(f.unvan ILIKE %s OR p.ada ILIKE %s OR p.parsel ILIKE %s OR p.pafta ILIKE %s OR p.kiralayan ILIKE %s)")
        a += [t] * 5
    if params.get("kullanim"):
        w.append("p.kullanim=%s"); a.append(params["kullanim"])
    if params.get("tapu") == "evet":
        w.append("p.tapu_alindi")
    if params.get("tapu") == "hayir":
        w.append("NOT p.tapu_alindi")
    return q(f"""SELECT p.*, f.unvan, f.durum, f.id fid FROM parsel p JOIN firma f ON f.id=p.firma_id
                 WHERE {' AND '.join(w)}
                 ORDER BY NULLIF(regexp_replace(p.ada,'\\D','','g'),'')::int NULLS LAST,
                          NULLIF(regexp_replace(p.parsel,'\\D','','g'),'')::int NULLS LAST, f.unvan""", a)


@app.get("/parseller", response_class=HTMLResponse)
def parseller(request: Request):
    params = dict(request.query_params)
    rows = parsel_listesi(params)
    top = {"alan": sum(float(r["alan_m2"] or 0) for r in rows), "kapali": sum(float(r["kapali_alan_m2"] or 0) for r in rows),
           "yillik": sum(float(r["yillik_borc"] or 0) for r in rows)}
    return sayfa(request, "parseller.html", rows=rows, f=params, top=top,
                 excel_url="/parseller.xlsx?" + urlencode({k: v for k, v in params.items() if v}))


@app.get("/parseller.xlsx")
def parseller_excel(request: Request):
    kol = [("ada", "Ada", 8), ("parsel", "Parsel", 8), ("pafta", "Pafta", 22), ("adres_kodu", "Adres Kodu", 14),
           ("unvan", "Firma", 45), ("kullanim", "Kullanım", 10), ("kiralayan", "Kiralayan", 35),
           ("alan_m2", "Arsa Alanı (m²)", 14), ("kapali_alan_m2", "Kapalı Alan (m²)", 14), ("tapu_alindi", "Tapu", 8),
           ("m2_birim_fiyat", "m² Birim Fiyat", 12), ("yillik_borc", "Yıllık Borç", 12), ("aylik_borc", "Aylık Borç", 12)]
    return excel("Parseller", kol, parsel_listesi(dict(request.query_params)), "arsin-osb-parseller.xlsx")


# ---------- rehber ----------
def rehber_verisi(sekme, params):
    t = f"%{(params.get('ara') or '').strip()}%"
    if sekme == "kisiler":
        w, a = ["(ad_soyad ILIKE %s OR coalesce(unvan,'') ILIKE %s)"], [t, t]
        if params.get("grup"):
            w.append("%s = ANY(gruplar)"); a.append(params["grup"])
        return q(f"SELECT * FROM kisi WHERE {' AND '.join(w)} ORDER BY ad_soyad", a)
    if sekme == "kurumlar":
        w, a = ["(ad ILIKE %s OR coalesce(yetkili,'') ILIKE %s OR coalesce(sehir,'') ILIKE %s)"], [t, t, t]
        if params.get("tur"):
            w.append("tur=%s"); a.append(params["tur"])
        return q(f"SELECT * FROM kurum WHERE {' AND '.join(w)} ORDER BY tur, ad", a)
    return q("SELECT * FROM rehber WHERE coalesce(firma_adi,'')||' '||coalesce(kisi_adi,'') ILIKE %s ORDER BY firma_adi, kisi_adi", (t,))


@app.get("/rehber", response_class=HTMLResponse)
def rehber(request: Request):
    params = dict(request.query_params)
    sekme = params.get("sekme") or "kisiler"
    gruplar = [r["g"] for r in q("SELECT DISTINCT unnest(gruplar) g FROM kisi ORDER BY 1")]
    turler = [r["tur"] for r in q("SELECT DISTINCT tur FROM kurum ORDER BY 1")]
    sayilar = q1("SELECT (SELECT count(*) FROM kisi) kisiler, (SELECT count(*) FROM kurum) kurumlar, (SELECT count(*) FROM rehber) telefonlar")
    return sayfa(request, "rehber.html", rows=rehber_verisi(sekme, params), sekme=sekme, f=params, gruplar=gruplar,
                 turler=turler, sayilar=sayilar, excel_url="/rehber.xlsx?" + urlencode({k: v for k, v in params.items() if v}))


@app.get("/rehber.xlsx")
def rehber_excel(request: Request):
    params = dict(request.query_params)
    sekme = params.get("sekme") or "kisiler"
    kol = {
        "kisiler": [("ad_soyad", "Ad Soyad", 28), ("unvan", "Ünvan", 40), ("kurum", "Kurum", 30), ("adres", "Adres", 40),
                    ("sehir", "Şehir", 14), ("gruplar", "Gruplar", 30)],
        "kurumlar": [("tur", "Tür", 20), ("ad", "Ad", 45), ("yetkili", "Yetkili", 25), ("telefon1", "Telefon", 16),
                     ("fax", "Faks", 16), ("eposta", "E-posta", 28), ("adres", "Adres", 40), ("sehir", "Şehir", 14)],
        "telefonlar": [("firma_adi", "Firma", 35), ("kisi_adi", "Kişi", 25), ("telefon1", "Telefon 1", 16),
                       ("telefon2", "Telefon 2", 16), ("telefon3", "Telefon 3", 16), ("eposta", "E-posta", 28)],
    }[sekme]
    return excel(sekme.capitalize(), kol, rehber_verisi(sekme, params), f"arsin-osb-{sekme}.xlsx")


# ---------- eğitimler ----------
@app.get("/egitimler", response_class=HTMLResponse)
def egitimler(request: Request):
    params = dict(request.query_params)
    t = f"%{(params.get('ara') or '').strip()}%"
    rows = q("""SELECT * FROM egitim WHERE coalesce(firma_adi,'')||' '||coalesce(konu,'')||' '||coalesce(egiticiler,'') ILIKE %s
                ORDER BY coalesce(baslangic, kayit_tarihi) DESC NULLS LAST""", (t,))
    return sayfa(request, "egitimler.html", rows=rows, f=params)


# ---------- veri kontrol ----------
@app.get("/veri-kontrol", response_class=HTMLResponse)
def veri_kontrol(request: Request):
    birlesen = q("SELECT id, unvan, birlesen_kayitlar, (SELECT count(*) FROM parsel p WHERE p.firma_id=f.id) parsel FROM firma f WHERE birlesen_kayitlar IS NOT NULL ORDER BY unvan")
    durumsuz = q("SELECT id, unvan FROM firma WHERE durum='belirsiz' ORDER BY unvan")
    parselsiz = q("SELECT id, unvan FROM firma f WHERE NOT EXISTS (SELECT 1 FROM parsel p WHERE p.firma_id=f.id) ORDER BY unvan")
    sektorsuz = q("SELECT id, unvan FROM firma WHERE sektor_id IS NULL ORDER BY unvan")
    return sayfa(request, "veri_kontrol.html", birlesen=birlesen, durumsuz=durumsuz, parselsiz=parselsiz, sektorsuz=sektorsuz)


# ---------- yıllık veriler (firma kartı) ----------
@app.post("/firmalar/{fid}/yillik")
async def yillik_ekle(request: Request, fid: int):
    form = await request.form()
    try:
        yil = int(form.get("yil") or 0)
    except ValueError:
        yil = 0
    if not 1990 <= yil <= date.today().year:
        return RedirectResponse(f"/firmalar/{fid}#yillik", 303)

    def tam(k):
        v = (form.get(k) or "").strip()
        return int(v) if v.isdigit() else None

    v = {k: tam(k) for k in ("calisan_sayisi", "kadin_calisan", "universite_mezunu", "engelli_calisan")}
    v["ihracat_tutari_usd"] = _sayi(form.get("ihracat_tutari_usd"))
    v["ithalat_tutari_usd"] = _sayi(form.get("ithalat_tutari_usd"))
    v["kapasite_kullanim"] = (form.get("kapasite_kullanim") or "").strip() or None
    with pool.connection() as con:
        yillik_kaydet(con, fid, yil, v, "Elle giriş", kullanici(request)["ad"])
    return RedirectResponse(f"/firmalar/{fid}#yillik", 303)


@app.post("/firmalar/{fid}/yillik/{yil}/sil")
def yillik_sil(request: Request, fid: int, yil: int):
    with pool.connection() as con:
        con.execute("DELETE FROM firma_yillik WHERE firma_id=%s AND yil=%s", (fid, yil))
    return RedirectResponse(f"/firmalar/{fid}#yillik", 303)


# ---------- hazır listeler ----------
_FIRMA_TEMEL = """SELECT f.*, s.ad sektor, s.nace,
       (SELECT string_agg(y.ad_soyad, ', ' ORDER BY y.sira) FROM yetkili y WHERE y.firma_id=f.id) yetkililer,
       (SELECT string_agg(coalesce(p.ada,'?')||'/'||coalesce(p.parsel,'?'), ', ' ORDER BY p.ada, p.parsel) FROM parsel p WHERE p.firma_id=f.id) parseller,
       (SELECT string_agg(p.adres_kodu, ', ') FROM parsel p WHERE p.firma_id=f.id) adres_kodlari,
       concat_ws(' ', f.adres1, f.adres2) adres
  FROM firma f LEFT JOIN sektor s ON s.id=f.sektor_id"""
_SEKTOR_SIRA = "s.nace NULLS LAST, s.ad NULLS LAST, f.unvan"
_PARSEL_SIRA = ("NULLIF(regexp_replace(p.ada,'\\D','','g'),'')::int NULLS LAST, "
                "NULLIF(regexp_replace(p.parsel,'\\D','','g'),'')::int NULLS LAST")

RAPORLAR = {
    "adres": dict(baslik="Adres Listesi", aciklama="Tüm firmaların adres ve iletişim bilgileri",
                  sql=f"{_FIRMA_TEMEL} ORDER BY f.unvan",
                  kol=[("unvan", "Firma Adı", 40), ("yetkililer", "Yetkili", 24), ("adres", "Adres", 40), ("sehir", "Şehir", 14),
                       ("posta_kodu", "Posta Kodu", 9), ("telefon1", "Telefon", 15), ("eposta", "E-posta", 24)]),
    "uretimde-adres": dict(baslik="Üretimdeki Firma Adres Listesi", aciklama="Durumu “üretimde” olan firmalar",
                           sql=f"{_FIRMA_TEMEL} WHERE f.durum='uretimde' ORDER BY f.unvan",
                           kol=[("unvan", "Firma Adı", 40), ("yetkililer", "Yetkili", 24), ("adres", "Adres", 40), ("sehir", "Şehir", 14),
                                ("posta_kodu", "Posta Kodu", 9), ("telefon1", "Telefon", 15), ("eposta", "E-posta", 24)]),
    "sektorel": dict(baslik="Firmaların Sektörel Dağılımı", aciklama="Sektöre göre gruplanmış firma listesi", grup="sektor",
                     sql=f"{_FIRMA_TEMEL} ORDER BY {_SEKTOR_SIRA}",
                     kol=[("unvan", "Firma Adı", 40), ("uretim_konusu", "Üretim Konusu", 40), ("yetkililer", "Yetkili", 24),
                          ("telefon1", "Telefon", 15)]),
    "sektorel-istihdam": dict(baslik="Sektörel Dağılım – İstihdam", aciklama="Sektöre göre çalışan sayıları ve ara toplamlar", grup="sektor",
                              sql=f"{_FIRMA_TEMEL} ORDER BY {_SEKTOR_SIRA}",
                              kol=[("unvan", "Firma Adı", 40), ("uretim_konusu", "Üretim Konusu", 34), ("calisan_sayisi", "Çalışan", 9, "n"),
                                   ("kadin_calisan", "Kadın", 8, "n"), ("universite_mezunu", "Üniv. Mezunu", 10, "n"),
                                   ("engelli_calisan", "Engelli", 8, "n")],
                              toplam=["calisan_sayisi", "kadin_calisan", "universite_mezunu", "engelli_calisan"]),
    "sektorel-istihdam-ihracat": dict(baslik="Sektörel Dağılım – İstihdam ve İhracat", aciklama="Sektöre göre çalışan sayısı ve ihracat", grup="sektor",
                                      sql=f"{_FIRMA_TEMEL} ORDER BY {_SEKTOR_SIRA}",
                                      kol=[("unvan", "Firma Adı", 40), ("calisan_sayisi", "Çalışan", 9, "n"),
                                           ("ihracat_tutari_usd", "İhracat ($)", 14, "n"), ("ihracat_ulkeler", "İhracat Ülkeleri", 40)],
                                      toplam=["calisan_sayisi", "ihracat_tutari_usd"]),
    "dis-ticaret": dict(baslik="İthalat – İhracat – Kapasite Bilgileri", aciklama="Kapasite, ihracat ve ithalat bilgileri girilmiş firmalar",
                        sql=f"""{_FIRMA_TEMEL} WHERE coalesce(f.uretim_kapasitesi, f.kapasite_kullanim, f.ihracat_ulkeler, f.ithalat_ulkeler,
                                f.ihracat_tutari_usd::text, f.ithalat_tutari_usd::text) IS NOT NULL ORDER BY f.unvan""",
                        kol=[("unvan", "Firma Adı", 34), ("uretim_kapasitesi", "Üretim Kapasitesi", 22), ("kapasite_kullanim", "Kap. Kullanımı", 10),
                             ("ihracat_tutari_usd", "İhracat ($)", 13, "n"), ("ihracat_ulkeler", "İhracat Ülkeleri", 26),
                             ("ithalat_tutari_usd", "İthalat ($)", 13, "n"), ("ithalat_ulkeler", "İthalat Ülkeleri", 22)],
                        toplam=["ihracat_tutari_usd", "ithalat_tutari_usd"]),
    "tapu": dict(baslik="Tapu Alan Firmalar", aciklama="Tapusu alınmış parseller",
                 sql=f"""SELECT f.unvan, f.id fid, p.ada||'/'||p.parsel parsel_no, p.pafta, p.alan_m2 FROM parsel p JOIN firma f ON f.id=p.firma_id
                         WHERE p.tapu_alindi ORDER BY f.unvan""",
                 kol=[("unvan", "Firma Adı", 44), ("parsel_no", "Ada/Parsel", 12), ("pafta", "Pafta", 20), ("alan_m2", "Alan (m²)", 12, "n2")],
                 toplam=["alan_m2"]),
    "calisan": dict(baslik="Çalışan Bilgileri", aciklama="Firma personel sayıları",
                    sql=f"{_FIRMA_TEMEL} WHERE coalesce(f.calisan_sayisi, f.kadin_calisan, f.universite_mezunu, f.engelli_calisan) IS NOT NULL ORDER BY f.unvan",
                    kol=[("unvan", "Firma Adı", 44), ("calisan_sayisi", "Çalışan", 9, "n"), ("kadin_calisan", "Kadın", 8, "n"),
                         ("universite_mezunu", "Üniv. Mezunu", 10, "n"), ("engelli_calisan", "Engelli", 8, "n")],
                    toplam=["calisan_sayisi", "kadin_calisan", "universite_mezunu", "engelli_calisan"]),
    "parsel": dict(baslik="Parsel Listesi", aciklama="Ada/parsel sırasıyla tüm parseller",
                   sql=f"""SELECT p.*, f.unvan, f.id fid, CASE p.kullanim WHEN 'kiraci' THEN 'Kiracı' ELSE 'Mal sahibi' END kullanim_ad
                           FROM parsel p JOIN firma f ON f.id=p.firma_id ORDER BY {_PARSEL_SIRA}, f.unvan""",
                   kol=[("ada", "Ada", 6), ("parsel", "Parsel", 7), ("pafta", "Pafta", 20), ("unvan", "Firma Adı", 40),
                        ("kullanim_ad", "Kullanım", 11), ("alan_m2", "Arsa (m²)", 12, "n2"), ("kapali_alan_m2", "Kapalı (m²)", 12, "n2")],
                   toplam=["alan_m2", "kapali_alan_m2"]),
    "kiracilar": dict(baslik="Kiralık Firma Listesi", aciklama="Kiracı firmalar ve kiraya veren mal sahipleri",
                      sql="""SELECT f.unvan, f.id fid, p.kiralayan, p.ada||'/'||p.parsel parsel_no, f.telefon1
                             FROM parsel p JOIN firma f ON f.id=p.firma_id WHERE p.kullanim='kiraci' ORDER BY f.unvan""",
                      kol=[("unvan", "Kiracı Firma", 40), ("kiralayan", "Kiraya Veren Mal Sahibi", 40), ("parsel_no", "Ada/Parsel", 12),
                           ("telefon1", "Telefon", 15)]),
    "tahsis": dict(baslik="Arsa Tahsisi Yapılan Firmalar", aciklama="Mal sahibi olarak parsel tahsis edilen firmalar, sektöre göre", grup="sektor",
                   sql=f"""SELECT f.unvan, f.id fid, s.ad sektor, p.ada||'/'||p.parsel parsel_no, p.alan_m2
                           FROM parsel p JOIN firma f ON f.id=p.firma_id LEFT JOIN sektor s ON s.id=f.sektor_id
                           WHERE p.kullanim='malik' ORDER BY {_SEKTOR_SIRA}""",
                   kol=[("unvan", "Firma Adı", 44), ("parsel_no", "Ada/Parsel", 12), ("alan_m2", "Alan (m²)", 12, "n2")],
                   toplam=["alan_m2"]),
    "adres-kodu": dict(baslik="Firma Adres Kod Listesi", aciklama="Firmaların UAVT adres kodları",
                       sql=f"{_FIRMA_TEMEL} ORDER BY f.unvan",
                       kol=[("unvan", "Firma Adı", 40), ("adres", "Adres", 40), ("sehir", "Şehir", 14), ("posta_kodu", "Posta Kodu", 9),
                            ("adres_kodlari", "Adres Kodu", 14)]),
    "firma-isimleri": dict(baslik="Firma İsimleri (Parsel No)", aciklama="Ada/parsel numarasıyla firma isimleri",
                           sql=f"""SELECT p.ada, p.parsel, f.unvan, f.id fid, CASE p.kullanim WHEN 'kiraci' THEN 'Kiracı' ELSE '' END kullanim_ad
                                   FROM parsel p JOIN firma f ON f.id=p.firma_id ORDER BY {_PARSEL_SIRA}""",
                           kol=[("ada", "Ada", 6), ("parsel", "Parsel", 7), ("unvan", "Firma Adı", 50), ("kullanim_ad", "", 9)]),
}


def rapor_verisi(kod: str):
    r = RAPORLAR[kod]
    rows = q(r["sql"])
    gruplar = []
    if r.get("grup"):
        for row in rows:
            ad = row.get(r["grup"]) or "Sektörü belirtilmemiş"
            if not gruplar or gruplar[-1]["ad"] != ad:
                gruplar.append({"ad": ad, "rows": []})
            gruplar[-1]["rows"].append(row)
    else:
        gruplar = [{"ad": None, "rows": rows}]
    for g in gruplar:
        g["toplam"] = {k: sum(float(x[k] or 0) for x in g["rows"]) for k in r.get("toplam", [])}
    genel = {k: sum(float(x[k] or 0) for x in rows) for k in r.get("toplam", [])}
    return r, rows, gruplar, genel


@app.get("/raporlar", response_class=HTMLResponse)
def raporlar(request: Request):
    sayilar = {k: len(q(v["sql"])) for k, v in RAPORLAR.items()}
    return sayfa(request, "raporlar.html", raporlar=RAPORLAR, sayilar=sayilar)


@app.get("/raporlar/{kod}", response_class=HTMLResponse)
def rapor(request: Request, kod: str):
    if kod not in RAPORLAR:
        return RedirectResponse("/raporlar", 303)
    r, rows, gruplar, genel = rapor_verisi(kod)
    return sayfa(request, "rapor.html", kod=kod, r=r, rows=rows, gruplar=gruplar, genel=genel, aktif="raporlar", bugun=date.today())


@app.get("/raporlar/{kod}/excel")
def rapor_excel(request: Request, kod: str):
    r, rows, _, _ = rapor_verisi(kod)
    kol = ([("sektor", "Sektör", 34)] if r.get("grup") else []) + [(k[0], k[1] or "Not", k[2]) for k in r["kol"]]
    return excel(r["baslik"], kol, rows, f"arsin-osb-{kod}.xlsx")


# ---------- etiketler ----------
ETIKET_GRUPLARI = {
    "tum": "Tüm firmalar",
    "uretimde": "Üretimdeki firmalar",
    "parsel-sahibi": "Parsel sahibi firmalar",
    "arsin-protokol": "Arsin protokol listesi",
    "trabzon-protokol": "Trabzon protokol listesi",
    "yonetim-kurulu": "Yönetim Kurulu",
}
ETIKET_OLCULERI = {  # sütun, satır, genişlik mm, yükseklik mm
    "3x7": ("A4 – 21 etiket (3×7, 70×42,3 mm)", 3, 7, 70.0, 42.3),
    "3x8": ("A4 – 24 etiket (3×8, 70×37 mm)", 3, 8, 70.0, 37.0),
    "2x7": ("A4 – 14 etiket (2×7, 105×42,3 mm)", 2, 7, 105.0, 42.3),
}


def etiket_listesi(grup: str, yetkili: bool):
    if grup in ("tum", "uretimde", "parsel-sahibi"):
        w = {"tum": "true", "uretimde": "f.durum='uretimde'",
             "parsel-sahibi": "EXISTS (SELECT 1 FROM parsel p WHERE p.firma_id=f.id AND p.kullanim='malik')"}[grup]
        rows = q(f"""SELECT f.unvan, f.adres1, f.adres2, f.sehir, f.posta_kodu,
                            (SELECT y.ad_soyad FROM yetkili y WHERE y.firma_id=f.id ORDER BY y.sira LIMIT 1) yetkili
                     FROM firma f WHERE {w} ORDER BY f.unvan""")
        return [{"satir1": f"Sn. {r['yetkili']}" if yetkili and r["yetkili"] else None, "satir2": r["unvan"],
                 "satir3": " ".join(x for x in (r["adres1"], r["adres2"]) if x),
                 "satir4": " ".join(x for x in (r["posta_kodu"], r["sehir"]) if x)} for r in rows]
    grup_adi = {"arsin-protokol": ["Protokol (Arsin)"], "trabzon-protokol": ["Protokol (Trabzon)"],
                "yonetim-kurulu": ["Yönetim Kurulu", "Yönetim Kurulu (Asıl)"]}[grup]
    rows = q("SELECT * FROM kisi WHERE gruplar && %s ORDER BY ad_soyad", (grup_adi,))
    return [{"satir1": f"Sn. {r['ad_soyad']}", "satir2": r["unvan"], "satir3": r["adres"] or r["kurum"],
             "satir4": r["sehir"]} for r in rows]


@app.get("/etiketler", response_class=HTMLResponse)
def etiketler(request: Request):
    sayilar = {k: len(etiket_listesi(k, True)) for k in ETIKET_GRUPLARI}
    return sayfa(request, "etiketler.html", gruplar=ETIKET_GRUPLARI, olculer=ETIKET_OLCULERI, sayilar=sayilar)


@app.get("/etiketler/bas", response_class=HTMLResponse)
def etiket_bas(request: Request, grup: str = "tum", olcu: str = "3x7", yetkili: str = "", bos: int = 0):
    if grup not in ETIKET_GRUPLARI or olcu not in ETIKET_OLCULERI:
        return RedirectResponse("/etiketler", 303)
    ad, sut, sat, gen, yuk = ETIKET_OLCULERI[olcu]
    etiketler_ = [None] * max(0, min(bos, sut * sat - 1)) + etiket_listesi(grup, yetkili == "on")
    sayfa_basi = sut * sat
    sayfalar = [etiketler_[i:i + sayfa_basi] for i in range(0, len(etiketler_), sayfa_basi)] or [[]]
    ust = (297 - sat * yuk) / 2
    yan = (210 - sut * gen) / 2
    return tpl.TemplateResponse(request, "etiket_baski.html", {
        "sayfalar": sayfalar, "sut": sut, "sat": sat, "gen": gen, "yuk": yuk, "ust": ust, "yan": yan,
        "baslik": ETIKET_GRUPLARI[grup], "olcu_ad": ad, "adet": len(etiketler_) - max(0, bos)})


# ---------- istatistik ----------
@app.get("/istatistik", response_class=HTMLResponse)
def istatistik(request: Request):
    bu_yil = date.today().year
    yillar = list(range(bu_yil - 4, bu_yil + 1))
    # Her yıl için: her firmanın o yıla kadar bilinen en son değeri (eksik yıllar bir önceki bilinen değerle taşınır)
    seri = q("""
        SELECT y.yil,
               sum(v.calisan_sayisi) calisan, sum(v.kadin_calisan) kadin, sum(v.ihracat_tutari_usd) ihracat,
               count(v.firma_id) FILTER (WHERE v.yil = y.yil) o_yil_girilen, count(v.firma_id) toplam_firma
        FROM unnest(%s::int[]) y(yil)
        LEFT JOIN LATERAL (
            SELECT DISTINCT ON (fy.firma_id) fy.*
            FROM firma_yillik fy WHERE fy.yil <= y.yil
            ORDER BY fy.firma_id, fy.yil DESC
        ) v ON true
        GROUP BY y.yil ORDER BY y.yil""", (yillar,))
    sektor = q("""SELECT coalesce(s.ad,'Sektörü belirtilmemiş') ad, count(*) firma, coalesce(sum(f.calisan_sayisi),0) calisan
                  FROM firma f LEFT JOIN sektor s ON s.id=f.sektor_id GROUP BY 1 ORDER BY calisan DESC""")
    g = {k: [(f'{r["yil"]}|{r["toplam_firma"]} firma', float(r[k]) if r[k] is not None else None) for r in seri]
         for k in ("calisan", "kadin", "ihracat")}
    return sayfa(request, "istatistik.html", seri=seri, g=g, sektor=sektor, bu_yil=bu_yil)


# ---------- eğitim kayıtları ----------
@app.get("/egitimler/yeni", response_class=HTMLResponse)
def egitim_yeni(request: Request):
    return sayfa(request, "egitim_duzenle.html", e={}, aktif="egitimler")


@app.get("/egitimler/{eid}/duzenle", response_class=HTMLResponse)
def egitim_duzenle(request: Request, eid: int):
    e = q1("SELECT * FROM egitim WHERE id=%s", (eid,))
    if not e:
        return RedirectResponse("/egitimler", 303)
    return sayfa(request, "egitim_duzenle.html", e=e, aktif="egitimler")


@app.post("/egitimler/kaydet")
async def egitim_kaydet(request: Request):
    form = await request.form()
    eid = int(form["id"]) if form.get("id") else None
    k = (form.get("katilimci_sayisi") or "").strip()
    v = dict(baslangic=form.get("baslangic") or None, firma_adi=(form.get("firma_adi") or "").strip() or None,
             konu=(form.get("konu") or "").strip() or None, katilimci_sayisi=int(k) if k.isdigit() else None,
             aciklama=(form.get("aciklama") or "").replace("\r\n", "\n").strip() or None)
    with pool.connection() as con:
        if eid:
            con.execute(f"UPDATE egitim SET {', '.join(f'{x}=%s' for x in v)} WHERE id=%s", [*v.values(), eid])
        else:
            con.execute(f"INSERT INTO egitim ({', '.join(v)}, kayit_tarihi) VALUES ({', '.join(['%s'] * len(v))}, current_date)", list(v.values()))
    return RedirectResponse("/egitimler", 303)


@app.post("/egitimler/{eid}/sil")
def egitim_sil(request: Request, eid: int):
    with pool.connection() as con:
        con.execute("DELETE FROM egitim WHERE id=%s", (eid,))
    return RedirectResponse("/egitimler", 303)


# ---------- İdari İşler (izin, sözleşme, kullanıcı yönetimi) ----------
from . import idari  # noqa: E402  (main içindeki yardımcıları kullanır)

app.include_router(idari.router)
from . import sozlesme  # noqa: E402
app.include_router(sozlesme.router)


@app.get("/yardim", response_class=HTMLResponse)
def yardim_sayfasi(request: Request, s: str = "", u: str = "/"):
    """Sayfa yardımı: solda sayfanın canlı görünümü (numaralı), sağda her numaranın açıklaması."""
    if s not in yardim.YARDIM:
        return RedirectResponse("/", 303)
    if not u.startswith("/") or u.startswith("//") or u.startswith("/yardim"):
        u = "/"
    return sayfa(request, "yardim.html", y_bilgi=yardim.YARDIM[s], y_ogeler=yardim.ogeler(s), y_url=u, aktif=request.query_params.get("a", ""))
