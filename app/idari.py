"""İdari İşler: personel yıllık/mazeret izinleri, sözleşme takibi, kullanıcı ve ayar yönetimi."""
from __future__ import annotations

import os
import re
import secrets
import uuid
from datetime import date, timedelta
from urllib.parse import quote

import bcrypt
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
IZIN_DURUM = {"birim": "Birim sorumlusu onayında", "asistan": "Yönetici asistanında", "mudur": "Müdür onayında",
              "onaylandi": "Onaylandı", "reddedildi": "Reddedildi", "iptal": "İptal edildi"}
TARAF_TURU = {"tedarikci": "Tedarikçi / hizmet alımı", "kurum": "Kurum / kamu", "firma": "OSB firması"}
PERIYOT = {"aylik": "Aylık", "3aylik": "3 aylık", "6aylik": "6 aylık", "yillik": "Yıllık", "tek": "Tek seferlik", "diger": "Düzensiz"}
PERIYOT_AY = {"aylik": 1, "3aylik": 3, "6aylik": 6, "yillik": 12}

tpl.env.globals.update(IZIN_TURLERI=IZIN_TURLERI, IZIN_DURUM=IZIN_DURUM, TARAF_TURU=TARAF_TURU, PERIYOT=PERIYOT)
tpl.env.filters["gun"] = lambda v: ("" if v is None else (f"{float(v):g}".replace(".", ",")))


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
    v = (v or "").strip().replace(".", "").replace(",", ".") if isinstance(v, str) else v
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


def belge_kaydet(tablo: str, kayit_id: int, dosya: UploadFile, aciklama: str | None, kim: str) -> str | None:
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
        con.execute("INSERT INTO belge (tablo, kayit_id, dosya_adi, yol, boyut, aciklama, yukleyen) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (tablo, kayit_id, os.path.basename(dosya.filename)[:200], yol, len(icerik), aciklama or None, kim))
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
    geri = "/izinlerim" if pid == u["personel_id"] else f"/personel/{pid}"
    if pid != u["personel_id"]:
        yetki(request, "asistan")
    if not pid:
        raise HTTPException(400, "Kullanıcınız bir personel kaydına bağlı değil.")
    p, o = personel_durumu(pid)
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
    # Birim sorumlusu yoksa ya da talep eden kendisiyse doğrudan asistana gider
    durum = "birim" if p["birim_sorumlusu_id"] and p["birim_sorumlusu_id"] != u["personel_id"] else "asistan"
    with pool.connection() as con:
        iid = con.execute("""INSERT INTO izin (personel_id, tur, baslangic, bitis, gun, cikis_saati, donus_saati, neden, izin_adresi,
                             izin_telefonu, durum, talep_eden) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                          (pid, tur, bas, bit, gun, form.get("cikis_saati") or None, form.get("donus_saati") or None,
                           (form.get("neden") or "").strip() or None, (form.get("izin_adresi") or "").strip() or None,
                           (form.get("izin_telefonu") or "").strip() or None, durum, u["ad_soyad"])).fetchone()["id"]
        hareket(con, iid, u["ad_soyad"], "Talep oluşturuldu")
        if durum == "asistan" and p["birim_sorumlusu_id"] == u["personel_id"]:
            hareket(con, iid, u["ad_soyad"], "Birim sorumlusu onayı atlandı (talep eden birim sorumlusu)")
    izin_bildir(iid)
    return RedirectResponse(f"/izin/{iid}?tamam=" + quote("Talebiniz oluşturuldu."), 303)


def izin_getir(request: Request, iid: int, *, yaz: bool = False):
    i = q1("""SELECT i.*, p.ad_soyad, p.tc_no, p.gorev, p.birim, p.ise_giris, p.dogum_tarihi, p.izin_duzeltme, p.adres, p.telefon,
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
        if islem in ("birim_uygun", "birim_red") and i["durum"] == "birim" and (sorumlu or y["asistan"]):
            if islem == "birim_uygun":
                con.execute("UPDATE izin SET durum='asistan', birim_onaylayan=%s, birim_zamani=now() WHERE id=%s", (kim, iid))
                yeni, log = "asistan", "Birim sorumlusu: Uygundur"
            else:
                con.execute("UPDATE izin SET durum='reddedildi', birim_onaylayan=%s, birim_zamani=now(), red_nedeni=%s WHERE id=%s", (kim, not_ or None, iid))
                yeni, log = "reddedildi", "Birim sorumlusu: Uygun değildir"
        elif islem == "sun" and i["durum"] == "asistan" and y["asistan"]:
            con.execute("UPDATE izin SET durum='mudur', hazirlayan=%s, hazirlama_zamani=now(), evrak_sayi=coalesce(%s, evrak_sayi) WHERE id=%s",
                        (kim, (form.get("evrak_sayi") or "").strip() or None, iid))
            yeni, log = "mudur", "Form ve ön yazı hazırlandı, müdüre sunuldu"
        elif islem in ("mudur_onay", "mudur_red") and i["durum"] in ("mudur", "asistan") and y["mudur"]:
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
        if form.get("onayla") == "on" and i["durum"] in ("asistan", "mudur"):
            imzalayan = (form.get("imzalayan") or "").strip() or ayar("mudur_adi") or "Bölge Müdürü"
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
    metin = ayar("on_yazi")
    for k, v in degerler.items():
        metin = metin.replace("{" + k + "}", str(v))
    return tpl.TemplateResponse(request, "onyazi.html", {"i": i, "metin": metin, "kurum": ayar("kurum_adi"),
                                                         "mudur_unvan": ayar("mudur_unvan"), "hazirlayan": i["hazirlayan"] or u_(request)["ad_soyad"],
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
    return FileResponse(tam, filename=b["dosya_adi"])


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
    return RedirectResponse(f"/izin/{b['kayit_id']}" if b["tablo"] == "izin" else f"/sozlesmeler/{b['kayit_id']}#belgeler", 303)


# ================= PERSONEL =================
def personel_listesi(sadece_aktif: bool = True):
    rows = q(f"""SELECT p.*, s.ad_soyad AS sorumlu_ad,
                        (SELECT coalesce(sum(gun),0) FROM izin i WHERE i.personel_id=p.id AND i.tur='yillik' AND i.durum='onaylandi' AND i.baslangic>=p.ise_giris) kul,
                        (SELECT coalesce(sum(gun),0) FROM izin i WHERE i.personel_id=p.id AND i.tur='yillik' AND i.durum IN ('birim','asistan','mudur')) bek,
                        (SELECT max(baslangic) FROM izin i WHERE i.personel_id=p.id AND i.durum='onaylandi') son_izin,
                        EXISTS (SELECT 1 FROM izin i WHERE i.personel_id=p.id AND i.durum='onaylandi' AND i.baslangic <= current_date
                                AND coalesce(i.bitis, i.baslangic) >= current_date) izinde
                 FROM personel p LEFT JOIN personel s ON s.id=p.birim_sorumlusu_id
                 {'WHERE p.aktif' if sadece_aktif else ''} ORDER BY p.ad_soyad""")
    for r in rows:
        r["o"] = ih.ozet(r, r["kul"], r["bek"])
    return rows


@router.get("/personel", response_class=HTMLResponse)
def personel(request: Request):
    yetki(request, "personel")
    tumu = request.query_params.get("tumu") == "1"
    return sayfa(request, "personel_liste.html", rows=personel_listesi(not tumu), tumu=tumu, aktif="personel")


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
    return sayfa(request, "personel_detay.html", p=p, o=o, izinler=izinler, yillar=yillar, dagilim=dagilim, hesap=kul,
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
             aktif=f.get("aktif") == "on", ayrilis_tarihi=tarih_(f.get("ayrilis_tarihi")), notlar=(f.get("notlar") or "").strip() or None)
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


# ================= SÖZLEŞMELER =================
def sozlesme_durum(s: dict) -> tuple[str, str]:
    if s["durum"] != "aktif":
        return ("Feshedildi" if s["durum"] == "feshedildi" else "Tamamlandı"), "kapali"
    if s["bitis"] and s["bitis"] < date.today():
        return ("Süresi doldu" + (" (otomatik yenilenir)" if s["otomatik_yenileme"] else "")), ("uyari" if s["otomatik_yenileme"] else "kotu")
    if s["bitis"] and (s["bitis"] - date.today()).days <= s["hatirlatma_gun"]:
        return f"{(s['bitis'] - date.today()).days} gün kaldı", "uyari"
    return "Aktif", "iyi"


def hatirlatmalar():
    with pool.connection() as con:
        return hatirlatma.ozet(con)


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
    elif d == "kapali":
        w.append("s.durum<>'aktif'")
    rows = q(f"""SELECT s.*, f.unvan AS firma_unvan,
                        (SELECT min(vade) FROM sozlesme_odeme o WHERE o.sozlesme_id=s.id AND NOT o.odendi) sonraki_vade,
                        (SELECT count(*) FROM sozlesme_odeme o WHERE o.sozlesme_id=s.id AND NOT o.odendi AND o.vade < current_date) geciken,
                        (SELECT count(*) FROM belge b WHERE b.tablo='sozlesme' AND b.kayit_id=s.id) belge_sayisi
                 FROM sozlesme s LEFT JOIN firma f ON f.id=s.firma_id WHERE {' AND '.join(w)}
                 ORDER BY s.bitis NULLS LAST, s.karsi_taraf""", a)
    for r in rows:
        r["durum_ad"], r["durum_sinif"] = sozlesme_durum(r)
    return rows


@router.get("/sozlesmeler", response_class=HTMLResponse)
def sozlesmeler(request: Request):
    yetki(request, "sozlesme")
    params = dict(request.query_params)
    return sayfa(request, "sozlesmeler.html", rows=sozlesme_listesi(params), f=params, h=hatirlatmalar(), aktif="sozlesmeler")


@router.get("/sozlesmeler/excel")
def sozlesmeler_excel(request: Request):
    yetki(request, "sozlesme")
    rows = sozlesme_listesi(dict(request.query_params))
    for r in rows:
        r["taraf"] = TARAF_TURU[r["taraf_turu"]]
        r["periyot"] = PERIYOT[r["odeme_periyodu"]]
    kol = [("karsi_taraf", "Kurum / Firma", 34), ("taraf", "Tür", 20), ("hizmet_turu", "Hizmet Türü", 24), ("sozlesme_no", "Sözleşme No", 14),
           ("baslangic", "Başlangıç", 12), ("bitis", "Bitiş", 12), ("bedel", "Sözleşme Bedeli", 16), ("para_birimi", "PB", 5),
           ("periyot", "Ödeme Periyodu", 14), ("odeme_tutari", "Ödeme Tutarı", 14), ("sonraki_vade", "Sonraki Vade", 12),
           ("geciken", "Geciken Ödeme", 12), ("durum_ad", "Durum", 18), ("sorumlu", "Sorumlu", 18)]
    return excel("Sözleşmeler", kol, rows, "arsin-osb-sozlesmeler.xlsx")


@router.get("/sozlesmeler/yeni", response_class=HTMLResponse)
def sozlesme_yeni(request: Request):
    yetki(request, "sozlesme")
    return sayfa(request, "sozlesme_duzenle.html", s={"taraf_turu": "tedarikci", "para_birimi": "TL", "odeme_periyodu": "aylik",
                                                     "hatirlatma_gun": 30, "durum": "aktif", "odeme_yonu": "odeme"},
                 firmalar=q("SELECT id, unvan FROM firma ORDER BY unvan"), aktif="sozlesmeler")


@router.get("/sozlesmeler/{sid}", response_class=HTMLResponse)
def sozlesme_detay(request: Request, sid: int):
    yetki(request, "sozlesme")
    s = q1("SELECT s.*, f.unvan AS firma_unvan FROM sozlesme s LEFT JOIN firma f ON f.id=s.firma_id WHERE s.id=%s", (sid,))
    if not s:
        raise HTTPException(404, "Sözleşme bulunamadı.")
    s["durum_ad"], s["durum_sinif"] = sozlesme_durum(s)
    odemeler = q("SELECT *, (vade - current_date) AS kalan FROM sozlesme_odeme WHERE sozlesme_id=%s ORDER BY vade", (sid,))
    top = {"plan": sum(float(o["tutar"] or 0) for o in odemeler), "odenen": sum(float(o["tutar"] or 0) for o in odemeler if o["odendi"])}
    return sayfa(request, "sozlesme_detay.html", s=s, odemeler=odemeler, top=top, belgeler=belgeler("sozlesme", sid), bugun=date.today(),
                 aktif="sozlesmeler", hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


@router.get("/sozlesmeler/{sid}/duzenle", response_class=HTMLResponse)
def sozlesme_duzenle(request: Request, sid: int):
    yetki(request, "sozlesme")
    s = q1("SELECT * FROM sozlesme WHERE id=%s", (sid,))
    if not s:
        raise HTTPException(404)
    return sayfa(request, "sozlesme_duzenle.html", s=s, firmalar=q("SELECT id, unvan FROM firma ORDER BY unvan"), aktif="sozlesmeler")


@router.post("/sozlesmeler/kaydet")
async def sozlesme_kaydet(request: Request):
    yetki(request, "sozlesme")
    f = await request.form()
    sid = int(f["id"]) if f.get("id") else None
    metin = lambda k: (f.get(k) or "").strip() or None  # noqa: E731
    gun = (f.get("odeme_gunu") or "").strip()
    v = dict(taraf_turu=f.get("taraf_turu") if f.get("taraf_turu") in TARAF_TURU else "tedarikci",
             firma_id=int(f["firma_id"]) if f.get("firma_id") else None, karsi_taraf=metin("karsi_taraf"), hizmet_turu=metin("hizmet_turu"),
             konu=metin("konu"), sozlesme_no=metin("sozlesme_no"), baslangic=tarih_(f.get("baslangic")), bitis=tarih_(f.get("bitis")),
             otomatik_yenileme=f.get("otomatik_yenileme") == "on", bedel=sayi_(f.get("bedel")), para_birimi=f.get("para_birimi") or "TL",
             kdv_dahil=f.get("kdv_dahil") == "on", odeme_yonu=f.get("odeme_yonu") if f.get("odeme_yonu") in ("odeme", "tahsilat") else "odeme",
             odeme_periyodu=f.get("odeme_periyodu") if f.get("odeme_periyodu") in PERIYOT else "aylik",
             odeme_tutari=sayi_(f.get("odeme_tutari")), odeme_gunu=int(gun) if gun.isdigit() and 1 <= int(gun) <= 31 else None,
             teminat_tutari=sayi_(f.get("teminat_tutari")), teminat_iade=f.get("teminat_iade") == "on", sorumlu=metin("sorumlu"),
             hatirlatma_gun=int(f.get("hatirlatma_gun") or 30), durum=f.get("durum") if f.get("durum") in ("aktif", "feshedildi", "tamamlandi") else "aktif",
             notlar=metin("notlar"), guncelleyen=u_(request)["ad_soyad"])
    if v["firma_id"] and not v["karsi_taraf"]:
        v["karsi_taraf"] = (q1("SELECT unvan FROM firma WHERE id=%s", (v["firma_id"],)) or {}).get("unvan")
    if not v["karsi_taraf"]:
        return RedirectResponse(f"/sozlesmeler/{sid}/duzenle" if sid else "/sozlesmeler/yeni", 303)
    with pool.connection() as con:
        if sid:
            con.execute(f"UPDATE sozlesme SET {', '.join(f'{k}=%s' for k in v)} WHERE id=%s", [*v.values(), sid])
        else:
            sid = con.execute(f"INSERT INTO sozlesme ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING id", list(v.values())).fetchone()["id"]
            if v["odeme_periyodu"] != "diger" and v["baslangic"] and v["odeme_tutari"]:
                odeme_plani_olustur(con, sid, f.get("gecmis_odendi") == "on")
    return RedirectResponse(f"/sozlesmeler/{sid}?tamam=" + quote("Kaydedildi."), 303)


def ay_ekle(d: date, n: int, gun: int | None = None) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    yil, ay = d.year + y, m + 1
    son = (date(yil + (ay == 12), ay % 12 + 1, 1) - timedelta(days=1)).day
    return date(yil, ay, min(gun or d.day, son))


def odeme_plani_olustur(con, sid: int, gecmis_odendi: bool = False) -> int:
    """Ödenmemiş planlı ödemeleri silip sözleşme süresi boyunca yeniden üretir."""
    s = con.execute("SELECT * FROM sozlesme WHERE id=%s", (sid,)).fetchone()
    if not s["baslangic"] or s["odeme_periyodu"] == "diger":
        return 0
    con.execute("DELETE FROM sozlesme_odeme WHERE sozlesme_id=%s AND NOT odendi AND coalesce(aciklama,'') LIKE 'Plan%%'", (sid,))
    odenmis = {r["vade"] for r in con.execute("SELECT vade FROM sozlesme_odeme WHERE sozlesme_id=%s", (sid,)).fetchall()}
    tarihler = []
    if s["odeme_periyodu"] == "tek":
        tarihler = [s["baslangic"]]
    else:
        adim, bitis = PERIYOT_AY[s["odeme_periyodu"]], s["bitis"] or ay_ekle(s["baslangic"], 12)
        ilk = ay_ekle(s["baslangic"], 0, s["odeme_gunu"])
        if ilk < s["baslangic"]:
            ilk = ay_ekle(ilk, 1, s["odeme_gunu"])
        n = 0
        while True:
            t = ay_ekle(ilk, adim * n, s["odeme_gunu"] or ilk.day)
            if t > bitis or n > 600:
                break
            tarihler.append(t)
            n += 1
    sayac = 0
    for i, t in enumerate(tarihler, 1):
        if t in odenmis:
            continue
        gecmis = gecmis_odendi and t < date.today()
        con.execute("INSERT INTO sozlesme_odeme (sozlesme_id, vade, tutar, aciklama, odendi, odeme_tarihi) VALUES (%s,%s,%s,%s,%s,%s)",
                    (sid, t, s["odeme_tutari"], f"Plan {i}/{len(tarihler)}", gecmis, t if gecmis else None))
        sayac += 1
    return sayac


@router.post("/sozlesmeler/{sid}/plan")
async def sozlesme_plan(request: Request, sid: int):
    yetki(request, "sozlesme")
    f = await request.form()
    with pool.connection() as con:
        n = odeme_plani_olustur(con, sid, f.get("gecmis_odendi") == "on")
    return RedirectResponse(f"/sozlesmeler/{sid}?tamam=" + quote(f"Ödeme planı oluşturuldu ({n} taksit).") + "#odemeler", 303)


@router.post("/sozlesmeler/{sid}/odeme")
async def sozlesme_odeme_ekle(request: Request, sid: int):
    yetki(request, "sozlesme")
    f = await request.form()
    vade = tarih_(f.get("vade"))
    if vade:
        with pool.connection() as con:
            con.execute("INSERT INTO sozlesme_odeme (sozlesme_id, vade, tutar, aciklama) VALUES (%s,%s,%s,%s)",
                        (sid, vade, sayi_(f.get("tutar")), (f.get("aciklama") or "").strip() or None))
    return RedirectResponse(f"/sozlesmeler/{sid}#odemeler", 303)


@router.post("/sozlesme-odeme/{oid}/durum")
async def sozlesme_odeme_durum(request: Request, oid: int):
    yetki(request, "sozlesme")
    f = await request.form()
    o = q1("SELECT * FROM sozlesme_odeme WHERE id=%s", (oid,))
    if not o:
        raise HTTPException(404)
    with pool.connection() as con:
        if f.get("islem") == "sil":
            con.execute("DELETE FROM sozlesme_odeme WHERE id=%s", (oid,))
        elif o["odendi"]:
            con.execute("UPDATE sozlesme_odeme SET odendi=false, odeme_tarihi=NULL WHERE id=%s", (oid,))
        else:
            con.execute("UPDATE sozlesme_odeme SET odendi=true, odeme_tarihi=%s, tutar=coalesce(%s, tutar) WHERE id=%s",
                        (tarih_(f.get("odeme_tarihi")) or date.today(), sayi_(f.get("tutar")), oid))
    return RedirectResponse(f"/sozlesmeler/{o['sozlesme_id']}#odemeler", 303)


@router.post("/sozlesmeler/{sid}/belge")
async def sozlesme_belge(request: Request, sid: int):
    yetki(request, "sozlesme")
    f = await request.form()
    hata = belge_kaydet("sozlesme", sid, f.get("dosya"), f.get("aciklama"), u_(request)["ad_soyad"])
    return RedirectResponse(f"/sozlesmeler/{sid}?" + (("hata=" + quote(hata)) if hata else ("tamam=" + quote("Belge yüklendi."))) + "#belgeler", 303)


@router.post("/sozlesmeler/{sid}/sil")
def sozlesme_sil(request: Request, sid: int):
    yetki(request, "yonetici")
    for b in belgeler("sozlesme", sid):
        tam = os.path.join(BELGE_DIZINI, b["yol"])
        if os.path.exists(tam):
            os.remove(tam)
    with pool.connection() as con:
        con.execute("DELETE FROM belge WHERE tablo='sozlesme' AND kayit_id=%s", (sid,))
        con.execute("DELETE FROM sozlesme WHERE id=%s", (sid,))
    return RedirectResponse("/sozlesmeler", 303)


# ================= KULLANICILAR VE AYARLAR =================
ROLLER = {"yonetici": "Yönetici (her şey)", "personel": "Portal – düzenleyebilir", "salt_okuma": "Portal – yalnız görüntüler",
          "calisan": "Portal yok (yalnız kendi izinleri)"}
tpl.env.globals["ROLLER"] = ROLLER


def ascii_ad(s: str) -> str:
    s = s.translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")).lower()
    return re.sub(r"[^a-z0-9]+", ".", s).strip(".")


@router.get("/kullanicilar", response_class=HTMLResponse)
def kullanicilar(request: Request):
    yetki(request, "yonetici")
    rows = q("""SELECT k.*, p.ad_soyad AS personel_ad FROM kullanici k LEFT JOIN personel p ON p.id=k.personel_id ORDER BY k.aktif DESC, k.ad_soyad""")
    hesapsiz = q("SELECT p.id, p.ad_soyad FROM personel p WHERE p.aktif AND NOT EXISTS (SELECT 1 FROM kullanici k WHERE k.personel_id=p.id) ORDER BY ad_soyad")
    return sayfa(request, "kullanicilar.html", rows=rows, hesapsiz=hesapsiz, aktif="kullanicilar")


@router.get("/kullanicilar/yeni", response_class=HTMLResponse)
def kullanici_yeni(request: Request):
    yetki(request, "yonetici")
    return sayfa(request, "kullanici_duzenle.html", k={"rol": "calisan", "aktif": True}, personeller=q("SELECT id, ad_soyad FROM personel ORDER BY ad_soyad"), aktif="kullanicilar")


@router.get("/kullanicilar/{kid}", response_class=HTMLResponse)
def kullanici_duzenle(request: Request, kid: int):
    yetki(request, "yonetici")
    k = q1("SELECT * FROM kullanici WHERE id=%s", (kid,))
    if not k:
        raise HTTPException(404)
    return sayfa(request, "kullanici_duzenle.html", k=k, personeller=q("SELECT id, ad_soyad FROM personel ORDER BY ad_soyad"), aktif="kullanicilar")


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
        for k in ("kurum_adi", "mudur_unvan", "mudur_adi", "hatirlatma_eposta", "on_yazi"):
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
    if y.get("personel"):
        o["izinde"] = q("""SELECT p.ad_soyad, i.bitis, i.tur FROM izin i JOIN personel p ON p.id=i.personel_id WHERE i.durum='onaylandi'
                           AND i.baslangic <= current_date AND coalesce(i.bitis, i.baslangic) >= current_date ORDER BY p.ad_soyad""")
    if y.get("sozlesme"):
        o["h"] = hatirlatmalar()
    return o
