"""İdari İşler: personel yıllık/mazeret izinleri, sözleşme takibi, kullanıcı ve ayar yönetimi."""
from __future__ import annotations

import os
import re
import secrets
import uuid
from datetime import date, timedelta
from urllib.parse import quote

import bcrypt
from jinja2 import Undefined
from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from . import eposta, hatirlatma
from . import izin_hesap as ih
from .db import pool, q, q1
from .main import excel, sayfa, tpl

router = APIRouter()

BELGE_DIZINI = os.environ.get("BELGE_DIZINI", os.path.join(os.path.dirname(__file__), "..", "veri", "belgeler"))
IZINLI_UZANTI = {".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx", ".xls", ".xlsx", ".tif", ".tiff"}
AZAMI_BOYUT = 25 * 1024 * 1024

IZIN_TURLERI = {"yillik": "Yıllık izin", "mazeret": "Mazeret izni", "ucretsiz": "Ücretsiz izin", "raporlu": "Raporlu", "diger": "Diğer"}
KADEME = {"personel": "Personel", "birim_amiri": "Birim amiri / sorumlusu", "mudur": "Bölge Müdürü"}
IZIN_DURUM = {"birim": "Birim sorumlusu onayında", "asistan": "Yönetici asistanında", "mudur": "Müdür onayında",
              "yk": "Yönetim Kurulu onayında",
              "onaylandi": "Onaylandı", "reddedildi": "Reddedildi", "iptal": "İptal edildi"}

tpl.env.globals.update(IZIN_TURLERI=IZIN_TURLERI, IZIN_DURUM=IZIN_DURUM, KADEME=KADEME)
tpl.env.filters["gun"] = lambda v: ("" if v is None or isinstance(v, Undefined) else (f"{float(v):g}".replace(".", ",")))


# ---------- yardımcılar ----------
def u_(request: Request) -> dict:
    return request.state.u


def yetki(request: Request, *anahtarlar: str):
    y = request.state.yetki
    if not any(y.get(a) for a in anahtarlar):
        raise HTTPException(403, "Bu sayfa için yetkiniz yok.")


def ayar(anahtar: str, varsayilan: str = "") -> str:
    r = q1("SELECT deger FROM ayar WHERE anahtar=%s", (anahtar,))
    return (r["deger"] if r and r["deger"] is not None else varsayilan)


def tatiller() -> dict:
    return {r["tarih"]: r["yarim"] for r in q("SELECT tarih, yarim FROM tatil")}


def tarih_(v) -> date | None:
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


def sayi_(v):
    """'1.250.000,50' / '1250000,5' / '1250000.50' / '12.5' → float."""
    if isinstance(v, str):
        v = v.strip().replace(" ", "").replace("₺", "").replace("TL", "")
        if "," in v:
            v = v.replace(".", "").replace(",", ".")
        elif v.count(".") == 1 and len(v.split(".")[1]) <= 2:
            pass
        else:
            v = v.replace(".", "")
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def personel_durumu(pid: int) -> tuple[dict, dict]:
    p = q1("SELECT p.*, s.ad_soyad AS sorumlu_ad FROM personel p LEFT JOIN personel s ON s.id=p.birim_sorumlusu_id WHERE p.id=%s", (pid,))
    if not p:
        raise HTTPException(404, "Personel bulunamadı.")
    k = q1("""SELECT coalesce(sum(gun) FILTER (WHERE durum='onaylandi'),0) AS kullanilan,
                     coalesce(sum(gun) FILTER (WHERE durum IN ('birim','asistan','mudur')),0) AS bekleyen
              FROM izin WHERE personel_id=%s AND tur='yillik' AND baslangic >= %s""", (pid, p["ise_giris"]))
    return p, ih.ozet(p, k["kullanilan"], k["bekleyen"])


def kullanilan_onceki(p: dict, haric_id: int | None = None) -> float:
    r = q1("""SELECT coalesce(sum(gun),0) AS s FROM izin WHERE personel_id=%s AND tur='yillik' AND durum='onaylandi'
              AND baslangic >= %s AND id IS DISTINCT FROM %s""", (p["id"], p["ise_giris"], haric_id))
    return float(r["s"])


def hareket(con, izin_id: int, kim: str, islem: str, not_: str | None = None):
    con.execute("INSERT INTO izin_hareket (izin_id, kullanici, islem, not_) VALUES (%s,%s,%s,%s)", (izin_id, kim, islem, not_ or None))


def belge_kaydet(tablo: str, kayit_id: int, dosya: UploadFile, aciklama: str | None, kim: str, tur: str | None = None) -> str | None:
    if not dosya or not dosya.filename:
        return "Dosya seçilmedi."
    uzanti = os.path.splitext(dosya.filename)[1].lower()
    if uzanti not in IZINLI_UZANTI:
        return f"Bu dosya türü yüklenemez ({uzanti}). İzin verilenler: PDF, resim, Word, Excel."
    icerik = dosya.file.read(AZAMI_BOYUT + 1)
    if len(icerik) > AZAMI_BOYUT:
        return "Dosya 25 MB'tan büyük olamaz."
    klasor = os.path.join(BELGE_DIZINI, tablo, str(kayit_id))
    os.makedirs(klasor, exist_ok=True)
    yol = os.path.join(tablo, str(kayit_id), f"{uuid.uuid4().hex}{uzanti}")
    with open(os.path.join(BELGE_DIZINI, yol), "wb") as f:
        f.write(icerik)
    with pool.connection() as con:
        con.execute("INSERT INTO belge (tablo, kayit_id, dosya_adi, yol, boyut, aciklama, yukleyen, tur) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (tablo, kayit_id, os.path.basename(dosya.filename)[:200], yol, len(icerik), aciklama or None, kim, tur))
    return None


def belgeler(tablo: str, kayit_id: int):
    return q("SELECT * FROM belge WHERE tablo=%s AND kayit_id=%s ORDER BY yukleme", (tablo, kayit_id))


# ---------- bildirimler ----------
def _epostalar(sql: str, args=()):
    return [r["e"] for r in q(sql, args) if r["e"]]


def izin_bildir(izin_id: int):
    """İzin yeni bir aşamaya geçtiğinde ilgili kişilere e-posta."""
    if not eposta.ayarli():
        return
    i = q1("""SELECT i.*, p.ad_soyad, p.eposta AS p_eposta, p.birim_sorumlusu_id, s.eposta AS s_eposta
              FROM izin i JOIN personel p ON p.id=i.personel_id LEFT JOIN personel s ON s.id=p.birim_sorumlusu_id WHERE i.id=%s""", (izin_id,))
    if not i:
        return
    ozet = (f"{i['ad_soyad']} · {IZIN_TURLERI[i['tur']]} · {ih_t(i['baslangic'])}"
            + (f" – {ih_t(i['bitis'])}" if i["bitis"] else "") + f" · {float(i['gun']):g} gün")
    link = eposta.portal_url(f"/izin/{izin_id}")
    kul_e = "SELECT coalesce(k.eposta, p.eposta) AS e FROM kullanici k LEFT JOIN personel p ON p.id=k.personel_id WHERE k.aktif AND "
    if i["durum"] == "birim":
        alici = [i["s_eposta"]] + _epostalar(kul_e + "k.personel_id=%s", (i["birim_sorumlusu_id"],))
        eposta.arka_planda(alici, f"İzin talebi onayınızı bekliyor: {i['ad_soyad']}", f"{ozet}\n\nOnaylamak için: {link}")
    elif i["durum"] == "asistan":
        eposta.arka_planda(_epostalar(kul_e + "k.izin_rol='asistan'"), f"İzin talebi hazırlanacak: {i['ad_soyad']}",
                           f"{ozet}\n\nBirim sorumlusu onayladı. Form ve ön yazı için: {link}")
    elif i["durum"] == "mudur":
        eposta.arka_planda(_epostalar(kul_e + "k.izin_rol='mudur'"), f"İzin talebi onayınızı bekliyor: {i['ad_soyad']}",
                           f"{ozet}\n\nİncelemek için: {link}")
    elif i["durum"] in ("onaylandi", "reddedildi"):
        alici = [i["p_eposta"]] + _epostalar(kul_e + "k.personel_id=%s", (i["personel_id"],))
        sonuc = "onaylandı" if i["durum"] == "onaylandi" else "reddedildi"
        eposta.arka_planda(alici, f"İzin talebiniz {sonuc}", f"{ozet}\n\nTalebiniz {sonuc}." +
                           (f"\nGerekçe: {i['red_nedeni']}" if i["red_nedeni"] else "") + f"\n{link}")


def ih_t(d):
    return d.strftime("%d.%m.%Y") if d else ""


# ================= İZİNLER =================
@router.get("/izin/hesapla")
def izin_hesapla(bas: str = "", bit: str = ""):
    b, e = tarih_(bas), tarih_(bit)
    if not b or not e or e < b:
        return JSONResponse({"gun": 0, "donus": None})
    t = tatiller()
    return JSONResponse({"gun": ih.is_gunu(b, e, t), "donus": ih.ise_donus(e, t).isoformat()})


@router.get("/izinlerim", response_class=HTMLResponse)
def izinlerim(request: Request):
    u = u_(request)
    if not u["personel_id"]:
        return sayfa(request, "izinlerim.html", p=None, o=None, izinler=[], aktif="izinlerim")
    p, o = personel_durumu(u["personel_id"])
    izinler = q("SELECT * FROM izin WHERE personel_id=%s ORDER BY baslangic DESC LIMIT 200", (p["id"],))
    return sayfa(request, "izinlerim.html", p=p, o=o, izinler=izinler, bugun=date.today(), aktif="izinlerim",
                 hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


@router.post("/izin/talep")
async def izin_talep(request: Request):
    u = u_(request)
    form = await request.form()
    pid = int(form.get("personel_id") or 0) or u["personel_id"]
    if not pid:
        raise HTTPException(400, "Kullanıcınız bir personel kaydına bağlı değil.")
    p, o = personel_durumu(pid)
    amiri = bool(u["personel_id"]) and p["birim_sorumlusu_id"] == u["personel_id"]   # birim amiri ekibi adına açıyor
    if pid != u["personel_id"] and not amiri:
        yetki(request, "asistan")
    if pid == u["personel_id"] and p["talep_acan"] == "amir" and not request.state.yetki["asistan"]:
        return RedirectResponse("/izinlerim?hata=" + quote(f"İzin talebiniz birim amiriniz {p['sorumlu_ad'] or ''} tarafından açılır."), 303)
    geri = "/izinlerim" if pid == u["personel_id"] else ("/ekibim" if amiri and not request.state.yetki["asistan"] else f"/personel/{pid}")
    tur = form.get("tur") if form.get("tur") in IZIN_TURLERI else "yillik"
    bas, bit = tarih_(form.get("baslangic")), tarih_(form.get("bitis"))
    if not bas or not bit or bit < bas:
        return RedirectResponse(f"{geri}?hata=" + quote("Başlangıç ve bitiş tarihlerini kontrol edin."), 303)
    gun = sayi_(form.get("gun")) or ih.is_gunu(bas, bit, tatiller())
    if gun <= 0:
        return RedirectResponse(f"{geri}?hata=" + quote("Seçilen aralıkta iş günü yok."), 303)
    if tur == "yillik" and gun > o["kullanilabilir"] and not request.state.yetki["asistan"]:
        return RedirectResponse(f"{geri}?hata=" + quote(f"Kullanılabilir izniniz {o['kullanilabilir']:g} gün; {gun:g} gün talep edilemez. Yönetici asistanıyla görüşün."), 303)
    cakisma = q1("""SELECT baslangic FROM izin WHERE personel_id=%s AND durum NOT IN ('reddedildi','iptal') AND bitis IS NOT NULL
                    AND baslangic <= %s AND bitis >= %s LIMIT 1""", (pid, bit, bas))
    if cakisma:
        return RedirectResponse(f"{geri}?hata=" + quote("Bu tarihlerde başka bir izin kaydı var."), 303)
    # Talebi birim amiri açtıysa birim onayı verilmiş sayılır; birim sorumlusu yoksa (birim amirleri, müdür) doğrudan asistana gider
    durum = "birim" if p["birim_sorumlusu_id"] and not amiri else "asistan"
    with pool.connection() as con:
        iid = con.execute("""INSERT INTO izin (personel_id, tur, baslangic, bitis, gun, cikis_saati, donus_saati, neden, izin_adresi,
                             izin_telefonu, durum, talep_eden) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                          (pid, tur, bas, bit, gun, form.get("cikis_saati") or None, form.get("donus_saati") or None,
                           (form.get("neden") or "").strip() or None, (form.get("izin_adresi") or "").strip() or None,
                           (form.get("izin_telefonu") or "").strip() or None, durum, u["ad_soyad"])).fetchone()["id"]
        hareket(con, iid, u["ad_soyad"], "Talep oluşturuldu" + (f" ({p['ad_soyad']} adına)" if pid != u["personel_id"] else ""))
        if amiri:
            con.execute("UPDATE izin SET birim_onaylayan=%s, birim_zamani=now() WHERE id=%s", (u["ad_soyad"], iid))
            hareket(con, iid, u["ad_soyad"], "Birim amiri talebi kendisi açtı: Uygundur")
    izin_bildir(iid)
    return RedirectResponse(f"/izin/{iid}?tamam=" + quote("Talebiniz oluşturuldu."), 303)


def izin_getir(request: Request, iid: int, *, yaz: bool = False):
    i = q1("""SELECT i.*, p.ad_soyad, p.tc_no, p.gorev, p.birim, p.kademe, p.ise_giris, p.dogum_tarihi, p.izin_duzeltme, p.adres, p.telefon,
                     p.birim_sorumlusu_id, s.ad_soyad AS sorumlu_ad
              FROM izin i JOIN personel p ON p.id=i.personel_id LEFT JOIN personel s ON s.id=p.birim_sorumlusu_id WHERE i.id=%s""", (iid,))
    if not i:
        raise HTTPException(404, "İzin kaydı bulunamadı.")
    u, y = u_(request), request.state.yetki
    kendi = i["personel_id"] == u["personel_id"]
    sorumlu = u["personel_id"] and i["birim_sorumlusu_id"] == u["personel_id"]
    if not (kendi or sorumlu or y["asistan"] or y["mudur"]):
        raise HTTPException(403, "Bu izin kaydını görme yetkiniz yok.")
    return i, kendi, sorumlu


@router.get("/izin/onay", response_class=HTMLResponse)
def izin_onay(request: Request):
    yetki(request, "izin_onay", "mudur")
    u, y = u_(request), request.state.yetki
    temel = """SELECT i.*, p.ad_soyad, p.gorev FROM izin i JOIN personel p ON p.id=i.personel_id WHERE """
    kuyruk = {
        "birim": q(temel + "i.durum='birim' AND p.birim_sorumlusu_id=%s ORDER BY i.talep_zamani", (u["personel_id"],)) if y["birim_onay"] else [],
        "asistan": q(temel + "i.durum='asistan' ORDER BY i.talep_zamani") if y["asistan"] else [],
        "mudur": q(temel + "i.durum='mudur' ORDER BY i.talep_zamani") if y["mudur"] or y["asistan"] else [],
        "yk": q(temel + "i.durum='yk' ORDER BY i.talep_zamani") if y["asistan"] or y["mudur"] else [],
    }
    son = q(temel + "i.durum IN ('onaylandi','reddedildi') AND i.kaynak='sistem' ORDER BY coalesce(i.mudur_zamani, i.talep_zamani) DESC LIMIT 15") \
        if y["asistan"] else []
    return sayfa(request, "izin_onay.html", kuyruk=kuyruk, son=son, aktif="izin_onay")


@router.get("/izin/{iid}", response_class=HTMLResponse)
def izin_detay(request: Request, iid: int):
    i, kendi, sorumlu = izin_getir(request, iid)
    p, o = personel_durumu(i["personel_id"])
    hareketler = q("SELECT * FROM izin_hareket WHERE izin_id=%s ORDER BY zaman", (iid,))
    return sayfa(request, "izin_detay.html", i=i, p=p, o=o, kendi=kendi, sorumlu=sorumlu, hareketler=hareketler,
                 belgeler=belgeler("izin", iid), aktif="izin_onay" if not kendi else "izinlerim",
                 hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


@router.post("/izin/{iid}/islem")
async def izin_islem(request: Request, iid: int):
    i, kendi, sorumlu = izin_getir(request, iid)
    u, y = u_(request), request.state.yetki
    form = await request.form()
    islem, not_ = form.get("islem"), (form.get("not") or "").strip()
    kim = u["ad_soyad"]
    yeni, log = None, None
    with pool.connection() as con:
        if kendi and islem not in ("iptal", "sun"):
            return RedirectResponse(f"/izin/{iid}?hata=" + quote("Kendi izin talebinizi onaylayamazsınız."), 303)
        if islem in ("birim_uygun", "birim_red") and i["durum"] == "birim" and (sorumlu or y["asistan"]):
            if islem == "birim_uygun":
                con.execute("UPDATE izin SET durum='asistan', birim_onaylayan=%s, birim_zamani=now() WHERE id=%s", (kim, iid))
                yeni, log = "asistan", "Birim sorumlusu: Uygundur"
            else:
                con.execute("UPDATE izin SET durum='reddedildi', birim_onaylayan=%s, birim_zamani=now(), red_nedeni=%s WHERE id=%s", (kim, not_ or None, iid))
                yeni, log = "reddedildi", "Birim sorumlusu: Uygun değildir"
        elif islem == "sun" and i["durum"] == "asistan" and y["asistan"]:
            hedef = "yk" if i["kademe"] == "mudur" else "mudur"
            con.execute("UPDATE izin SET durum=%s, hazirlayan=%s, hazirlama_zamani=now(), evrak_sayi=coalesce(%s, evrak_sayi) WHERE id=%s",
                        (hedef, kim, (form.get("evrak_sayi") or "").strip() or None, iid))
            yeni, log = hedef, ("Form ve ön yazı hazırlandı, Yönetim Kurulu onayına sunuldu" if hedef == "yk"
                                else "Form ve ön yazı hazırlandı, müdüre sunuldu")
        elif islem in ("yk_onay", "yk_red") and i["durum"] == "yk" and (y["asistan"] or y["yonetici"]):
            karar = (form.get("karar") or "").strip()
            onaylayan = "Yönetim Kurulu" + (f" ({karar})" if karar else "")
            if islem == "yk_onay":
                con.execute("UPDATE izin SET durum='onaylandi', mudur_onaylayan=%s, mudur_zamani=now() WHERE id=%s", (onaylayan, iid))
                yeni, log = "onaylandi", "Yönetim Kurulu onayladı"
            else:
                con.execute("UPDATE izin SET durum='reddedildi', mudur_onaylayan=%s, mudur_zamani=now(), red_nedeni=%s WHERE id=%s", (onaylayan, not_ or None, iid))
                yeni, log = "reddedildi", "Yönetim Kurulu uygun görmedi"
            not_ = " · ".join(x for x in (karar and f"Karar: {karar}", not_) if x)
        elif islem in ("mudur_onay", "mudur_red") and i["durum"] in ("mudur", "asistan") and y["mudur"] and i["kademe"] != "mudur":
            if islem == "mudur_onay":
                con.execute("UPDATE izin SET durum='onaylandi', mudur_onaylayan=%s, mudur_zamani=now() WHERE id=%s", (kim, iid))
                yeni, log = "onaylandi", "Müdür onayladı"
            else:
                con.execute("UPDATE izin SET durum='reddedildi', mudur_onaylayan=%s, mudur_zamani=now(), red_nedeni=%s WHERE id=%s", (kim, not_ or None, iid))
                yeni, log = "reddedildi", "Müdür reddetti"
        elif islem == "iptal" and i["durum"] not in ("reddedildi", "iptal") and ((kendi and i["durum"] != "onaylandi") or y["asistan"]):
            con.execute("UPDATE izin SET durum='iptal' WHERE id=%s", (iid,))
            yeni, log = "iptal", "İptal edildi"
        if not log:
            return RedirectResponse(f"/izin/{iid}?hata=" + quote("Bu işlem şu aşamada yapılamaz ya da yetkiniz yok."), 303)
        hareket(con, iid, kim, log, not_)
    izin_bildir(iid)
    return RedirectResponse(f"/izin/{iid}?tamam=" + quote(log), 303)


@router.post("/izin/{iid}/belge")
async def izin_belge(request: Request, iid: int):
    i, kendi, sorumlu = izin_getir(request, iid)
    yetki(request, "asistan")
    form = await request.form()
    kim = u_(request)["ad_soyad"]
    hata = belge_kaydet("izin", iid, form.get("dosya"), form.get("aciklama"), kim)
    if hata:
        return RedirectResponse(f"/izin/{iid}?hata=" + quote(hata), 303)
    with pool.connection() as con:
        hareket(con, iid, kim, "Belge yüklendi", form.get("aciklama"))
        if form.get("onayla") == "on" and i["durum"] in ("asistan", "mudur", "yk"):
            imzalayan = (form.get("imzalayan") or "").strip() or \
                ("Yönetim Kurulu" if i["kademe"] == "mudur" else (ayar("mudur_adi") or "Bölge Müdürü"))
            con.execute("UPDATE izin SET durum='onaylandi', mudur_onaylayan=%s, mudur_zamani=now(), hazirlayan=coalesce(hazirlayan,%s), "
                        "hazirlama_zamani=coalesce(hazirlama_zamani, now()) WHERE id=%s", (f"{imzalayan} (ıslak imza)", kim, iid))
            hareket(con, iid, kim, "İmzalı onay belgesi yüklendi, izin onaylandı", imzalayan)
            izin_bildir(iid)
    return RedirectResponse(f"/izin/{iid}?tamam=" + quote("Belge yüklendi."), 303)


@router.get("/izin/{iid}/form", response_class=HTMLResponse)
def izin_formu(request: Request, iid: int):
    i, _, _ = izin_getir(request, iid)
    p, o = personel_durumu(i["personel_id"])
    onceki = kullanilan_onceki(p, haric_id=iid)
    dagilim, asan = ih.yil_dagilimi(p, onceki, float(i["gun"]) if i["tur"] == "yillik" else 0)
    donus = ih.ise_donus(i["bitis"], tatiller()) if i["bitis"] else None
    sablon = "form_fr27.html" if i["tur"] == "yillik" else "form_fr28.html"
    return tpl.TemplateResponse(request, sablon, {"i": i, "p": p, "dagilim": dagilim, "asan": asan, "donus": donus,
                                                  "kurum": ayar("kurum_adi"), "mudur_unvan": ayar("mudur_unvan"), "mudur_adi": ayar("mudur_adi")})


@router.get("/izin/{iid}/onyazi", response_class=HTMLResponse)
def izin_onyazi(request: Request, iid: int):
    yetki(request, "asistan", "mudur")
    i, _, _ = izin_getir(request, iid)
    p, o = personel_durumu(i["personel_id"])
    onceki = kullanilan_onceki(p, haric_id=iid)
    hak = o["hak"]
    degerler = {
        "ad_soyad": i["ad_soyad"], "gorev": i["gorev"] or "personel", "bas": ih_t(i["baslangic"]), "bit": ih_t(i["bitis"]),
        "gun": f"{float(i['gun']):g}", "bugun": ih_t(date.today()), "kalan_once": f"{hak - onceki:g}",
        "kalan_sonra": f"{hak - onceki - float(i['gun']):g}", "tur": IZIN_TURLERI[i["tur"]].lower(),
        "birim_sorumlusu": i["birim_onaylayan"] or "", "neden": i["neden"] or "",
    }
    metin = ayar("on_yazi_mudur" if i["kademe"] == "mudur" else "on_yazi")
    for k, v in degerler.items():
        metin = metin.replace("{" + k + "}", str(v))
    return tpl.TemplateResponse(request, "onyazi.html", {"i": i, "metin": metin, "kurum": ayar("kurum_adi"),
                                                         "mudur_unvan": ayar("mudur_unvan"), "yk": i["kademe"] == "mudur", "hazirlayan": i["hazirlayan"] or u_(request)["ad_soyad"],
                                                         "bugun": date.today()})


@router.get("/belge/{bid}")
def belge_indir(request: Request, bid: int):
    b = q1("SELECT * FROM belge WHERE id=%s", (bid,))
    if not b:
        raise HTTPException(404)
    if b["tablo"] == "izin":
        izin_getir(request, b["kayit_id"])
    else:
        yetki(request, "sozlesme")
    tam = os.path.realpath(os.path.join(BELGE_DIZINI, b["yol"]))
    if not tam.startswith(os.path.realpath(BELGE_DIZINI)) or not os.path.exists(tam):
        raise HTTPException(404, "Dosya bulunamadı.")
    goster = request.query_params.get("goster") == "1" and os.path.splitext(tam)[1].lower() in (".pdf", ".jpg", ".jpeg", ".png")
    return FileResponse(tam, filename=b["dosya_adi"], content_disposition_type="inline" if goster else "attachment")


@router.post("/belge/{bid}/sil")
def belge_sil(request: Request, bid: int):
    b = q1("SELECT * FROM belge WHERE id=%s", (bid,))
    if not b:
        raise HTTPException(404)
    yetki(request, "asistan" if b["tablo"] == "izin" else "sozlesme")
    tam = os.path.realpath(os.path.join(BELGE_DIZINI, b["yol"]))
    if tam.startswith(os.path.realpath(BELGE_DIZINI)) and os.path.exists(tam):
        os.remove(tam)
    with pool.connection() as con:
        con.execute("DELETE FROM belge WHERE id=%s", (bid,))
    if b["tablo"] == "izin":
        return RedirectResponse(f"/izin/{b['kayit_id']}#belgeler", 303)
    if b["tablo"] == "sozlesme_odeme":
        o = q1("SELECT sozlesme_id FROM sozlesme_odeme WHERE id=%s", (b["kayit_id"],))
        return RedirectResponse(f"/sozlesmeler/{o['sozlesme_id'] if o else ''}#odemeler", 303)
    return RedirectResponse(f"/sozlesmeler/{b['kayit_id']}#belgeler", 303)


# ================= PERSONEL =================
def personel_listesi(sadece_aktif: bool = True, sorumlu_id: int | None = None):
    kosul = ["p.aktif"] if sadece_aktif else []
    if sorumlu_id:
        kosul.append(f"p.birim_sorumlusu_id={int(sorumlu_id)}")
    rows = q(f"""SELECT p.*, s.ad_soyad AS sorumlu_ad,
                        (SELECT coalesce(sum(gun),0) FROM izin i WHERE i.personel_id=p.id AND i.tur='yillik' AND i.durum='onaylandi' AND i.baslangic>=p.ise_giris) kul,
                        (SELECT coalesce(sum(gun),0) FROM izin i WHERE i.personel_id=p.id AND i.tur='yillik' AND i.durum IN ('birim','asistan','mudur')) bek,
                        (SELECT max(baslangic) FROM izin i WHERE i.personel_id=p.id AND i.durum='onaylandi') son_izin,
                        EXISTS (SELECT 1 FROM izin i WHERE i.personel_id=p.id AND i.durum='onaylandi' AND i.baslangic <= current_date
                                AND coalesce(i.bitis, i.baslangic) >= current_date) izinde
                 FROM personel p LEFT JOIN personel s ON s.id=p.birim_sorumlusu_id
                 {('WHERE ' + ' AND '.join(kosul)) if kosul else ''} ORDER BY p.ad_soyad""")
    for r in rows:
        r["o"] = ih.ozet(r, r["kul"], r["bek"])
    return rows


@router.get("/personel", response_class=HTMLResponse)
def personel(request: Request):
    yetki(request, "personel")
    tumu = request.query_params.get("tumu") == "1"
    return sayfa(request, "personel_liste.html", rows=personel_listesi(not tumu), tumu=tumu, aktif="personel",
                 hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


@router.get("/ekibim", response_class=HTMLResponse)
def ekibim(request: Request):
    """Birim amirinin ekibi: bakiyeler, ekip adına izin talebi, ekibin izinleri."""
    yetki(request, "birim_onay")
    u = u_(request)
    ekip = personel_listesi(True, u["personel_id"])
    izinler = q("""SELECT i.*, p.ad_soyad FROM izin i JOIN personel p ON p.id=i.personel_id
                   WHERE p.birim_sorumlusu_id=%s AND (i.durum IN ('birim','asistan','mudur') OR coalesce(i.bitis, i.baslangic) >= current_date - 60)
                   ORDER BY i.baslangic DESC LIMIT 100""", (u["personel_id"],))
    return sayfa(request, "ekibim.html", ekip=ekip, izinler=izinler, bugun=date.today(), aktif="ekibim",
                 hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


@router.post("/personel/birim-excel")
async def personel_birim_excel(request: Request):
    """'Personel birim amirleri' Excel'inden görev, birim, kademe, birim amiri ve e-posta bilgilerini işler (ada göre eşleşir)."""
    yetki(request, "asistan")
    import io
    import openpyxl
    from .izin_import import anahtar
    f = await request.form()
    d = f.get("dosya")
    if not d or not getattr(d, "filename", None):
        return RedirectResponse("/personel?hata=" + quote("Dosya seçilmedi."), 303)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(d.file.read()), data_only=True)
    except Exception:
        return RedirectResponse("/personel?hata=" + quote("Excel dosyası okunamadı."), 303)
    ws = wb["Personel"] if "Personel" in wb.sheetnames else wb.worksheets[0]
    satirlar = list(ws.iter_rows(values_only=True))
    bas_i = next((i for i, r in enumerate(satirlar) if r and any(str(c or "").strip() == "Ad Soyad" for c in r)), None)
    if bas_i is None:
        return RedirectResponse("/personel?hata=" + quote("'Ad Soyad' başlığı bulunamadı."), 303)
    bas = [str(c or "").strip() for c in satirlar[bas_i]]
    kol = lambda ad: bas.index(ad) if ad in bas else None  # noqa: E731
    k_ad, k_gorev, k_birim, k_amir_mi, k_amir, k_rol, k_eposta = (kol("Ad Soyad"), kol("Görev / Unvan"), kol("Birim"), kol("Birim amiri mi?"),
                                                                   kol("Bağlı olduğu birim amiri"), kol("İzin akışındaki rolü"), kol("E-posta"))
    personel = {anahtar(r["ad_soyad"]): r for r in q("SELECT id, ad_soyad FROM personel")}
    deger = lambda r, k: (str(r[k]).strip() if k is not None and k < len(r) and r[k] not in (None, "") else None)  # noqa: E731
    islenen, bulunamayan = 0, []
    with pool.connection() as con:
        for r in satirlar[bas_i + 1:]:
            ad = deger(r, k_ad)
            if not ad:
                continue
            p = personel.get(anahtar(ad))
            if not p:
                bulunamayan.append(ad)
                continue
            rol = (deger(r, k_rol) or "").lower()
            kademe = "mudur" if "müdür" in rol else ("birim_amiri" if "amir" in rol or (deger(r, k_amir_mi) or "").lower() == "evet" else "personel")
            amir_ad = deger(r, k_amir)
            amir = personel.get(anahtar(amir_ad)) if amir_ad else None
            if amir_ad and not amir:
                bulunamayan.append(f"{amir_ad} (birim amiri olarak)")
            amir_id = amir["id"] if amir and amir["id"] != p["id"] else None
            con.execute("""UPDATE personel SET talep_acan=%s WHERE id=%s""",
                        ("amir" if amir_id and kademe == "personel" else "kendisi", p["id"]))
            con.execute("""UPDATE personel SET gorev=coalesce(%s, gorev), birim=coalesce(%s, birim), eposta=coalesce(%s, eposta),
                           kademe=%s, birim_sorumlusu_id=%s WHERE id=%s""",
                        (deger(r, k_gorev), deger(r, k_birim), deger(r, k_eposta), kademe,
                         amir["id"] if amir and amir["id"] != p["id"] else None, p["id"]))
            islenen += 1
    mesaj = f"{islenen} personelin birim bilgisi güncellendi."
    if bulunamayan:
        return RedirectResponse("/personel?tamam=" + quote(mesaj) + "&hata=" + quote("Eşleşmeyen adlar: " + ", ".join(bulunamayan)), 303)
    return RedirectResponse("/personel?tamam=" + quote(mesaj), 303)


@router.get("/personel/excel")
def personel_excel(request: Request):
    yetki(request, "personel")
    rows = personel_listesi()
    for r in rows:
        r.update(kidem=r["o"]["kidem"], yas=r["o"]["yas"], hak=r["o"]["hak"], kullanilan=r["o"]["kullanilan"], kalan=r["o"]["kalan"],
                 bekleyen=r["o"]["bekleyen"], sonraki=r["o"]["sonraki_tarih"], sonraki_gun=r["o"]["sonraki_gun"])
    kol = [("ad_soyad", "Ad Soyad", 26), ("gorev", "Görev", 20), ("ise_giris", "İşe Giriş", 12), ("kidem", "Kıdem (yıl)", 10),
           ("yas", "Yaş", 6), ("hak", "Hak Edilen", 11), ("kullanilan", "Kullanılan", 11), ("kalan", "Kalan", 9),
           ("bekleyen", "Onay Bekleyen", 12), ("sonraki", "Sonraki Hak Tarihi", 16), ("sonraki_gun", "Sonraki Hak (gün)", 14),
           ("sorumlu_ad", "Birim Sorumlusu", 22)]
    return excel("Yıllık İzin", kol, rows, "arsin-osb-personel-izin.xlsx")


@router.get("/personel/yeni", response_class=HTMLResponse)
def personel_yeni(request: Request):
    yetki(request, "personel")
    return sayfa(request, "personel_duzenle.html", p={"aktif": True, "izin_duzeltme": 0}, tumu=q("SELECT id, ad_soyad FROM personel WHERE aktif ORDER BY ad_soyad"), aktif="personel")


@router.get("/personel/{pid}", response_class=HTMLResponse)
def personel_detay(request: Request, pid: int):
    yetki(request, "personel")
    p, o = personel_durumu(pid)
    izinler = q("SELECT * FROM izin WHERE personel_id=%s ORDER BY baslangic DESC", (pid,))
    yillar = ih.hak_yillari(p["ise_giris"], p["dogum_tarihi"])
    dagilim, _ = ih.yil_dagilimi(p, o["kullanilan"], 0)
    kul = q1("SELECT kullanici_adi FROM kullanici WHERE personel_id=%s", (pid,))
    ekip = q("SELECT id, ad_soyad, gorev, talep_acan FROM personel WHERE birim_sorumlusu_id=%s AND aktif ORDER BY ad_soyad", (pid,))
    return sayfa(request, "personel_detay.html", p=p, o=o, izinler=izinler, yillar=yillar, dagilim=dagilim, hesap=kul, bagli=ekip,
                 bugun=date.today(), aktif="personel", hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


@router.get("/personel/{pid}/duzenle", response_class=HTMLResponse)
def personel_duzenle(request: Request, pid: int):
    yetki(request, "personel")
    p, _ = personel_durumu(pid)
    return sayfa(request, "personel_duzenle.html", p=p, tumu=q("SELECT id, ad_soyad FROM personel WHERE aktif AND id<>%s ORDER BY ad_soyad", (pid,)), aktif="personel")


@router.post("/personel/kaydet")
async def personel_kaydet(request: Request):
    yetki(request, "personel")
    f = await request.form()
    pid = int(f["id"]) if f.get("id") else None
    v = dict(ad_soyad=(f.get("ad_soyad") or "").strip(), tc_no=(f.get("tc_no") or "").strip() or None, gorev=(f.get("gorev") or "").strip() or None,
             birim=(f.get("birim") or "").strip() or None, ise_giris=tarih_(f.get("ise_giris")), dogum_tarihi=tarih_(f.get("dogum_tarihi")),
             birim_sorumlusu_id=int(f["birim_sorumlusu_id"]) if f.get("birim_sorumlusu_id") else None,
             telefon=(f.get("telefon") or "").strip() or None, eposta=(f.get("eposta") or "").strip() or None,
             adres=(f.get("adres") or "").strip() or None, izin_duzeltme=sayi_(f.get("izin_duzeltme")) or 0,
             aktif=f.get("aktif") == "on", ayrilis_tarihi=tarih_(f.get("ayrilis_tarihi")), notlar=(f.get("notlar") or "").strip() or None,
             kademe=f.get("kademe") if f.get("kademe") in KADEME else "personel",
             talep_acan="amir" if f.get("talep_acan") == "amir" and f.get("birim_sorumlusu_id") else "kendisi")
    if not v["ad_soyad"] or not v["ise_giris"]:
        return RedirectResponse(f"/personel/{pid}/duzenle" if pid else "/personel/yeni", 303)
    if pid and v["birim_sorumlusu_id"] == pid:
        v["birim_sorumlusu_id"] = None
    with pool.connection() as con:
        if pid:
            con.execute(f"UPDATE personel SET {', '.join(f'{k}=%s' for k in v)} WHERE id=%s", [*v.values(), pid])
        else:
            pid = con.execute(f"INSERT INTO personel ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING id", list(v.values())).fetchone()["id"]
    return RedirectResponse(f"/personel/{pid}?tamam=" + quote("Kaydedildi."), 303)


@router.post("/personel/{pid}/izin-ekle")
async def personel_izin_ekle(request: Request, pid: int):
    """Geçmiş / kâğıt üzerinde onaylanmış izni doğrudan onaylı olarak işler."""
    yetki(request, "asistan")
    f = await request.form()
    bas, bit = tarih_(f.get("baslangic")), tarih_(f.get("bitis")) or tarih_(f.get("baslangic"))
    tur = f.get("tur") if f.get("tur") in IZIN_TURLERI else "yillik"
    gun = sayi_(f.get("gun")) or (ih.is_gunu(bas, bit, tatiller()) if bas and bit else 0)
    if not bas or not gun:
        return RedirectResponse(f"/personel/{pid}?hata=" + quote("Tarih ve gün sayısı gerekli."), 303)
    kim = u_(request)["ad_soyad"]
    with pool.connection() as con:
        iid = con.execute("""INSERT INTO izin (personel_id, tur, baslangic, bitis, gun, neden, durum, kaynak, talep_eden, mudur_onaylayan, mudur_zamani)
                             VALUES (%s,%s,%s,%s,%s,%s,'onaylandi','elle giriş',%s,%s,now()) RETURNING id""",
                          (pid, tur, bas, bit, gun, (f.get("neden") or "").strip() or None, kim, f"{kim} (elle giriş)")).fetchone()["id"]
        hareket(con, iid, kim, "Onaylı izin elle işlendi")
    return RedirectResponse(f"/personel/{pid}?tamam=" + quote("İzin işlendi."), 303)


# ================= RESMİ TATİLLER =================
@router.get("/tatiller", response_class=HTMLResponse)
def tatil_liste(request: Request):
    yetki(request, "asistan")
    return sayfa(request, "tatiller.html", rows=q("SELECT * FROM tatil WHERE tarih >= current_date - 365 ORDER BY tarih"), aktif="tatiller")


@router.post("/tatiller/ekle")
async def tatil_ekle(request: Request):
    yetki(request, "asistan")
    f = await request.form()
    t = tarih_(f.get("tarih"))
    if t and (f.get("ad") or "").strip():
        with pool.connection() as con:
            con.execute("INSERT INTO tatil (tarih, ad, yarim) VALUES (%s,%s,%s) ON CONFLICT (tarih) DO UPDATE SET ad=EXCLUDED.ad, yarim=EXCLUDED.yarim",
                        (t, f["ad"].strip(), f.get("yarim") == "on"))
    return RedirectResponse("/tatiller", 303)


@router.post("/tatiller/{t}/sil")
def tatil_sil(request: Request, t: str):
    yetki(request, "asistan")
    with pool.connection() as con:
        con.execute("DELETE FROM tatil WHERE tarih=%s", (tarih_(t),))
    return RedirectResponse("/tatiller", 303)


# ================= KULLANICILAR VE AYARLAR =================
ROLLER = {"yonetici": "Yönetici (her şey)", "personel": "Portal – düzenleyebilir", "salt_okuma": "Portal – yalnız görüntüler",
          "calisan": "Portal yok (yalnız kendi izinleri)"}
tpl.env.globals["ROLLER"] = ROLLER


def ascii_ad(s: str) -> str:
    s = s.translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")).lower()
    return re.sub(r"[^a-z0-9]+", ".", s).strip(".")


PERSONEL_SECIM_SQL = """SELECT p.id, p.ad_soyad, p.eposta, p.gorev, p.birim, p.kademe, p.talep_acan, p.aktif, s.ad_soyad AS amir,
       (SELECT string_agg(e.ad_soyad, ', ' ORDER BY e.ad_soyad) FROM personel e WHERE e.birim_sorumlusu_id=p.id AND e.aktif) AS ekip,
       (SELECT k.id FROM kullanici k WHERE k.personel_id=p.id LIMIT 1) AS hesap_id
FROM personel p LEFT JOIN personel s ON s.id=p.birim_sorumlusu_id ORDER BY p.aktif DESC, p.ad_soyad"""


@router.get("/kullanicilar", response_class=HTMLResponse)
def kullanicilar(request: Request):
    yetki(request, "yonetici")
    rows = q("""SELECT k.*, p.ad_soyad AS personel_ad FROM kullanici k LEFT JOIN personel p ON p.id=k.personel_id ORDER BY k.aktif DESC, k.ad_soyad""")
    hesapsiz = [p for p in q(PERSONEL_SECIM_SQL) if p["aktif"] and not p["hesap_id"]]
    return sayfa(request, "kullanicilar.html", rows=rows, hesapsiz=hesapsiz, aktif="kullanicilar")


@router.get("/kullanicilar/yeni", response_class=HTMLResponse)
def kullanici_yeni(request: Request):
    yetki(request, "yonetici")
    pid = request.query_params.get("personel")
    k = {"rol": "calisan", "aktif": True, "personel_id": int(pid) if pid and pid.isdigit() else None}
    if k["personel_id"]:
        var = q1("SELECT id FROM kullanici WHERE personel_id=%s", (k["personel_id"],))
        if var:
            return RedirectResponse(f"/kullanicilar/{var['id']}", 303)
    return sayfa(request, "kullanici_duzenle.html", k=k, personeller=q(PERSONEL_SECIM_SQL), aktif="kullanicilar")


@router.get("/kullanicilar/{kid}", response_class=HTMLResponse)
def kullanici_duzenle(request: Request, kid: int):
    yetki(request, "yonetici")
    k = q1("SELECT * FROM kullanici WHERE id=%s", (kid,))
    if not k:
        raise HTTPException(404)
    return sayfa(request, "kullanici_duzenle.html", k=k, personeller=q(PERSONEL_SECIM_SQL), aktif="kullanicilar")


@router.post("/kullanicilar/kaydet")
async def kullanici_kaydet(request: Request):
    yetki(request, "yonetici")
    f = await request.form()
    kid = int(f["id"]) if f.get("id") else None
    v = dict(kullanici_adi=(f.get("kullanici_adi") or "").strip().lower(), ad_soyad=(f.get("ad_soyad") or "").strip(),
             eposta=(f.get("eposta") or "").strip() or None, rol=f.get("rol") if f.get("rol") in ROLLER else "calisan",
             personel_id=int(f["personel_id"]) if f.get("personel_id") else None,
             izin_rol=f.get("izin_rol") if f.get("izin_rol") in ("asistan", "mudur") else None,
             sozlesme_yetki=f.get("sozlesme_yetki") == "on", aktif=f.get("aktif") == "on")
    if kid == request.state.u["id"]:
        v.update(rol="yonetici", aktif=True)  # kendi yöneticiliğini kaldıramaz
    if v["personel_id"]:
        p = q1("SELECT ad_soyad, eposta FROM personel WHERE id=%s", (v["personel_id"],))
        baska = q1("SELECT kullanici_adi FROM kullanici WHERE personel_id=%s AND id IS DISTINCT FROM %s", (v["personel_id"], kid))
        if baska:
            return HTMLResponse(f"Bu personelin zaten bir hesabı var ({baska['kullanici_adi']}). <a href='javascript:history.back()'>Geri</a>", 400)
        v["ad_soyad"] = v["ad_soyad"] or p["ad_soyad"]
        v["eposta"] = v["eposta"] or p["eposta"]
    elif f.get("personelsiz") != "on":
        return HTMLResponse("Listeden bir personel seçin ya da 'personel kaydı olmayan hesap' kutusunu işaretleyin. <a href='javascript:history.back()'>Geri</a>", 400)
    parola = f.get("parola") or ""
    if not v["kullanici_adi"] or not v["ad_soyad"] or (not kid and len(parola) < 10) or (parola and len(parola) < 10):
        return HTMLResponse("Kullanıcı adı, ad soyad ve en az 10 karakterlik parola gerekli. <a href='javascript:history.back()'>Geri</a>", 400)
    with pool.connection() as con:
        if kid:
            con.execute(f"UPDATE kullanici SET {', '.join(f'{k}=%s' for k in v)} WHERE id=%s", [*v.values(), kid])
        else:
            kid = con.execute(f"INSERT INTO kullanici ({', '.join(v)}, parola_hash, parola_degistir) VALUES ({', '.join(['%s'] * len(v))}, %s, true) RETURNING id",
                              [*v.values(), bcrypt.hashpw(parola.encode(), bcrypt.gensalt()).decode()]).fetchone()["id"]
            parola = ""
        if parola:
            con.execute("UPDATE kullanici SET parola_hash=%s, parola_degistir=true WHERE id=%s", (bcrypt.hashpw(parola.encode(), bcrypt.gensalt()).decode(), kid))
    return RedirectResponse("/kullanicilar", 303)


@router.post("/kullanicilar/personelden")
def kullanici_personelden(request: Request):
    """Hesabı olmayan aktif personele 'yalnız kendi izinleri' rolünde hesap açar; geçici parolalar bir kez gösterilir."""
    yetki(request, "yonetici")
    olusan = []
    with pool.connection() as con:
        for p in con.execute("SELECT * FROM personel p WHERE aktif AND NOT EXISTS (SELECT 1 FROM kullanici k WHERE k.personel_id=p.id) ORDER BY ad_soyad").fetchall():
            ad = ascii_ad(p["ad_soyad"]) or f"personel{p['id']}"
            aday, n = ad, 2
            while con.execute("SELECT 1 FROM kullanici WHERE kullanici_adi=%s", (aday,)).fetchone():
                aday, n = f"{ad}{n}", n + 1
            parola = secrets.token_urlsafe(9)
            con.execute("""INSERT INTO kullanici (kullanici_adi, ad_soyad, parola_hash, rol, personel_id, eposta, parola_degistir)
                           VALUES (%s,%s,%s,'calisan',%s,%s,true)""", (aday, p["ad_soyad"], bcrypt.hashpw(parola.encode(), bcrypt.gensalt()).decode(), p["id"], p["eposta"]))
            olusan.append({"ad_soyad": p["ad_soyad"], "kullanici_adi": aday, "parola": parola})
    return sayfa(request, "kullanici_olusturuldu.html", olusan=olusan, aktif="kullanicilar")


@router.get("/ayarlar", response_class=HTMLResponse)
def ayarlar(request: Request):
    yetki(request, "yonetici")
    return sayfa(request, "ayarlar.html", a={r["anahtar"]: r["deger"] for r in q("SELECT * FROM ayar")}, smtp=eposta.ayarli(), aktif="ayarlar")


@router.post("/ayarlar")
async def ayarlar_kaydet(request: Request):
    yetki(request, "yonetici")
    f = await request.form()
    with pool.connection() as con:
        for k in ("kurum_adi", "mudur_unvan", "mudur_adi", "hatirlatma_eposta", "on_yazi", "on_yazi_mudur"):
            con.execute("INSERT INTO ayar (anahtar, deger) VALUES (%s,%s) ON CONFLICT (anahtar) DO UPDATE SET deger=EXCLUDED.deger",
                        (k, (f.get(k) or "").replace("\r\n", "\n").strip()))
    return RedirectResponse("/ayarlar?tamam=1", 303)


@router.post("/ayarlar/deneme-eposta")
def ayarlar_deneme(request: Request):
    yetki(request, "yonetici")
    alici = [a.strip() for a in re.split(r"[,;\s]+", ayar("hatirlatma_eposta")) if a.strip()]
    ok = eposta.gonder(alici, "Arsin OSB Portalı – deneme e-postası", "E-posta ayarları çalışıyor.")
    return RedirectResponse("/ayarlar?tamam=" + ("eposta" if ok else "eposta_hata"), 303)


# ---------- özet ekranı için idari kutu ----------
def idari_ozet(y: dict, u: dict) -> dict:
    o = {}
    if y.get("birim_onay"):
        o["birim"] = q1("SELECT count(*) AS n FROM izin i JOIN personel p ON p.id=i.personel_id WHERE i.durum='birim' AND p.birim_sorumlusu_id=%s",
                        (u["personel_id"],))["n"]
    if y.get("asistan"):
        o["asistan"] = q1("SELECT count(*) AS n FROM izin WHERE durum='asistan'")["n"]
    if y.get("mudur") or y.get("asistan"):
        o["mudur"] = q1("SELECT count(*) AS n FROM izin WHERE durum='mudur'")["n"]
    if y.get("asistan"):
        o["yk"] = q1("SELECT count(*) AS n FROM izin WHERE durum='yk'")["n"]
    if y.get("personel"):
        o["izinde"] = q("""SELECT p.ad_soyad, i.bitis, i.tur FROM izin i JOIN personel p ON p.id=i.personel_id WHERE i.durum='onaylandi'
                           AND i.baslangic <= current_date AND coalesce(i.bitis, i.baslangic) >= current_date ORDER BY p.ad_soyad""")
    if y.get("sozlesme"):
        with pool.connection() as con:
            o["h"] = hatirlatma.ozet(con)
    return o
