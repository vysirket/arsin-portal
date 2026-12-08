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
from . import izin_form
from . import izin_hesap as ih
from .db import pool, q, q1
from .main import excel, sayfa, tpl

router = APIRouter()

BELGE_DIZINI = os.environ.get("BELGE_DIZINI", os.path.join(os.path.dirname(__file__), "..", "veri", "belgeler"))
IZINLI_UZANTI = {".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx", ".xls", ".xlsx", ".tif", ".tiff"}
AZAMI_BOYUT = 25 * 1024 * 1024

IZIN_TURLERI = {"yillik": "Yıllık izin", "mazeret": "Mazeret izni", "ucretsiz": "Ücretsiz izin", "raporlu": "Raporlu", "diger": "Diğer"}
KADEME = {"personel": "Personel", "birim_amiri": "Birim amiri / sorumlusu", "mudur": "Bölge Müdürü"}
IZIN_DURUM = {"birim": "Birim amiri onayında", "asistan": "Bölge müdürü onayında", "mudur": "Bölge müdürü onayında",
              "yk": "Onaylandı · YK imzalı evrak bekleniyor", "evrak": "Onaylandı · imzalı evrak bekleniyor",
              "onaylandi": "Onaylandı", "reddedildi": "Reddedildi", "iptal": "İptal edildi"}
BEKLEYEN = ("birim", "asistan", "mudur", "yk", "evrak")
EVRAK_TURU = {"form": "İmzalı izin formu (FR.27 / FR.28)", "dilekce": "İmzalı dilekçe", "form_dilekce": "İmzalı form + dilekçe (tek dosya)",
              "yk": "Yönetim Kurulu kararı", "diger": "Diğer"}

tpl.env.globals.update(IZIN_TURLERI=IZIN_TURLERI, IZIN_DURUM=IZIN_DURUM, KADEME=KADEME, EVRAK_TURU=EVRAK_TURU)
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


def iptal_edebilir(i: dict, u: dict, y: dict) -> bool:
    """İzni yalnız Bölge Müdürü ya da personelin birim amiri iptal edebilir."""
    return bool(y.get("mudur") or (u.get("personel_id") and i.get("birim_sorumlusu_id") == u["personel_id"]))


def evrak_yuklenebilir(i: dict) -> bool:
    """Sistem akışındaki izne taranmış evrak ancak Bölge Müdürü sistemden onay verdikten sonra yüklenebilir.
    Excel'den aktarılan ya da elle işlenen geçmiş izinler arşiv kaydıdır, onlara her zaman yüklenebilir."""
    if i.get("kaynak") != "sistem":
        return True
    return i["durum"] in ("evrak", "yk", "onaylandi") and bool(i.get("mudur_zamani"))


def mudur_mu(personel_id: int | None) -> bool:
    """Personel Bölge Müdürü mü? (personel kademesi ya da bağlı kullanıcı hesabının müdür rolü)"""
    if not personel_id:
        return False
    return bool(q1("""SELECT 1 AS x FROM personel p WHERE p.id=%s AND (p.kademe='mudur' OR EXISTS
                      (SELECT 1 FROM kullanici k WHERE k.personel_id=p.id AND k.aktif AND k.izin_rol='mudur'))""", (personel_id,)))


def personel_durumu(pid: int) -> tuple[dict, dict]:
    p = q1("SELECT p.*, s.ad_soyad AS sorumlu_ad FROM personel p LEFT JOIN personel s ON s.id=p.birim_sorumlusu_id WHERE p.id=%s", (pid,))
    if not p:
        raise HTTPException(404, "Personel bulunamadı.")
    k = q1("""SELECT coalesce(sum(gun) FILTER (WHERE durum='onaylandi'),0) AS kullanilan,
                     coalesce(sum(gun) FILTER (WHERE durum IN ('birim','asistan','mudur','yk','evrak')),0) AS bekleyen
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


def bildirim_ekle(kullanici_ids, metin: str, link: str | None = None, tur: str = "bilgi"):
    ids = {k for k in kullanici_ids if k}
    if not ids:
        return
    with pool.connection() as con:
        for k in ids:
            con.execute("INSERT INTO bildirim (kullanici_id, metin, link, tur) VALUES (%s,%s,%s,%s)", (k, metin, link, tur))


def izin_bildir(izin_id: int):
    """İzin yeni bir aşamaya geçtiğinde: sıradaki onaylayana e-posta; sonuçlandığında talep sahibine, talebi açana ve
    birim amirine uygulama içi bildirim (+ e-posta). Bekleyen onaylar sol menüde sayı olarak zaten görünür."""
    i = q1("""SELECT i.*, p.ad_soyad, p.eposta AS p_eposta, p.birim_sorumlusu_id, s.eposta AS s_eposta
              FROM izin i JOIN personel p ON p.id=i.personel_id LEFT JOIN personel s ON s.id=p.birim_sorumlusu_id WHERE i.id=%s""", (izin_id,))
    if not i:
        return
    ozet = (f"{i['ad_soyad']} · {IZIN_TURLERI[i['tur']]} · {ih_t(i['baslangic'])}"
            + (f" – {ih_t(i['bitis'])}" if i["bitis"] and i["bitis"] != i["baslangic"] else "") + f" · {float(i['gun']):g} gün")
    link_yol = f"/izin/{izin_id}"
    if i["durum"] in ("onaylandi", "reddedildi", "iptal"):
        alicilar = [r["id"] for r in q("SELECT id FROM kullanici WHERE aktif AND personel_id IN (%s, %s)",
                                       (i["personel_id"], i["birim_sorumlusu_id"] or 0))]
        alicilar.append(i.get("talep_eden_id"))
        sonuc = {"onaylandi": "onaylandı", "reddedildi": "reddedildi", "iptal": "iptal edildi"}[i["durum"]]
        bildirim_ekle(alicilar, f"İzin {sonuc}: {ozet}" + (f" — {i['red_nedeni']}" if i["red_nedeni"] else ""),
                      link_yol, "onay" if i["durum"] == "onaylandi" else "red")
    if not eposta.ayarli():
        return
    link = eposta.portal_url(link_yol)
    kul_e = "SELECT coalesce(k.eposta, p.eposta) AS e FROM kullanici k LEFT JOIN personel p ON p.id=k.personel_id WHERE k.aktif AND "
    if i["durum"] == "birim":
        alici = [i["s_eposta"]] + _epostalar(kul_e + "k.personel_id=%s", (i["birim_sorumlusu_id"],))
        eposta.arka_planda(alici, f"İzin talebi onayınızı bekliyor: {i['ad_soyad']}", f"{ozet}\n\nOnaylamak için: {link}")
    elif i["durum"] == "mudur":
        eposta.arka_planda(_epostalar(kul_e + "k.izin_rol='mudur'"), f"İzin talebi onayınızı bekliyor: {i['ad_soyad']}", f"{ozet}\n\n{link}")
    elif i["durum"] in ("evrak", "yk"):
        neden = "Bölge Müdürü onayladı" if i["durum"] == "evrak" else "Bölge Müdürünün izni, Yönetim Kurulu onayı gerekiyor"
        eposta.arka_planda(_epostalar(kul_e + "k.izin_rol='asistan'"), f"İzin evrakı hazırlanacak: {i['ad_soyad']}",
                           f"{ozet}\n\n{neden}. Formu yazdırıp imzalatın, taranmış hâlini izne yükleyin: {link}")
    elif i["durum"] in ("onaylandi", "reddedildi"):
        alici = [i["p_eposta"]] + _epostalar(kul_e + "k.personel_id=%s", (i["personel_id"],))
        sonuc = "onaylandı" if i["durum"] == "onaylandi" else "reddedildi"
        eposta.arka_planda(alici, f"İzin talebiniz {sonuc}", f"{ozet}\n\nTalebiniz {sonuc}." +
                           (f"\nGerekçe: {i['red_nedeni']}" if i["red_nedeni"] else "") + f"\n{link}")


def onay_sayilari(u: dict | None, y: dict) -> dict:
    """Sol menüdeki rozetler: kullanıcının işlem yapması gereken izinler (işlem yapılana kadar kalır)."""
    if not u:
        return {}
    o = {"birim": 0, "mudur": 0, "evrak": 0}
    if y.get("birim_onay"):
        o["birim"] = q1("""SELECT count(*) AS n FROM izin i JOIN personel p ON p.id=i.personel_id
                           WHERE i.durum='birim' AND p.birim_sorumlusu_id=%s""", (u["personel_id"],))["n"]
    if y.get("mudur"):
        o["mudur"] = q1("SELECT count(*) AS n FROM izin WHERE durum IN ('mudur','asistan')")["n"]
    if y.get("sekreterya"):
        o["evrak"] = q1("SELECT count(*) AS n FROM izin WHERE durum IN ('evrak','yk')")["n"]
    o["toplam"] = o["birim"] + o["mudur"] + o["evrak"]
    if y.get("sozlesme"):
        o["geciken"] = q1("""SELECT count(*) AS n FROM sozlesme_odeme o JOIN sozlesme s ON s.id=o.sozlesme_id
                             WHERE NOT o.odendi AND s.durum='aktif' AND o.vade < current_date""")["n"]
    return o


def bildirimlerim(u: dict | None) -> list:
    if not u:
        return []
    return q("SELECT * FROM bildirim WHERE kullanici_id=%s AND NOT okundu ORDER BY olusturma DESC LIMIT 20", (u["id"],))


@router.post("/bildirim/okundu")
async def bildirim_okundu(request: Request):
    f = await request.form()
    with pool.connection() as con:
        if f.get("id"):
            con.execute("UPDATE bildirim SET okundu=true WHERE id=%s AND kullanici_id=%s", (int(f["id"]), u_(request)["id"]))
        else:
            con.execute("UPDATE bildirim SET okundu=true WHERE kullanici_id=%s", (u_(request)["id"],))
    geri = f.get("geri") or request.headers.get("referer") or "/"
    return RedirectResponse(geri if geri.startswith("/") or "://" in geri else "/", 303)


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


def gorulebilir_personel(request: Request) -> list[dict]:
    """Kullanıcının izin bilgisini görebileceği personel: kendisi + birim amiriyse ekibi; asistan/müdür/yönetici ise herkes."""
    u, y = u_(request), request.state.yetki
    if y.get("asistan") or y.get("mudur"):
        rows = personel_listesi(True)
    elif y.get("birim_onay"):
        rows = personel_listesi(True, u["personel_id"])
    else:
        rows = []
    if u["personel_id"] and not any(r["id"] == u["personel_id"] for r in rows):
        rows = [r for r in personel_listesi(False) if r["id"] == u["personel_id"]] + rows
    return rows


@router.get("/izinlerim", response_class=HTMLResponse)
def izinlerim(request: Request):
    u, y = u_(request), request.state.yetki
    kisiler = gorulebilir_personel(request)
    baskalari = [r for r in kisiler if r["id"] != u["personel_id"]]
    k = request.query_params.get("k") or (str(u["personel_id"]) if u["personel_id"] else ("ekip" if baskalari else ""))
    ctx = dict(kisiler=kisiler, baskalari=baskalari, secili=k, aktif="izinlerim",
               hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"), bugun=date.today())
    # birimlere göre gruplu seçici
    gruplar = {}
    for r in baskalari:
        gruplar.setdefault(r["birim"] or "Birimi belirtilmemiş", []).append(r)
    ctx["gruplar"] = sorted(gruplar.items(), key=lambda g: g[0])
    if k == "ekip" or not k:
        return sayfa(request, "izinlerim.html", p=None, o=None, izinler=[], **ctx)
    if not k.isdigit() or not any(r["id"] == int(k) for r in kisiler):
        raise HTTPException(403, "Bu personelin izinlerini görme yetkiniz yok.")
    p, o = personel_durumu(int(k))
    izinler = q("""SELECT i.*, (SELECT count(*) FROM belge b WHERE b.tablo='izin' AND b.kayit_id=i.id) AS belge_sayisi
                   FROM izin i WHERE personel_id=%s ORDER BY baslangic DESC LIMIT 300""", (p["id"],))
    kendi = p["id"] == u["personel_id"]
    amiri = bool(u["personel_id"]) and p["birim_sorumlusu_id"] == u["personel_id"]
    talep_acabilir = y.get("asistan") or amiri or (kendi and p["talep_acan"] == "kendisi")
    return sayfa(request, "izinlerim.html", p=p, o=o, izinler=izinler, kendi=kendi, amiri=amiri, talep_acabilir=talep_acabilir, **ctx)


@router.get("/ekibim")
def ekibim_yonlendir():
    return RedirectResponse("/izinlerim?k=ekip", 303)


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
        return RedirectResponse(f"/izinlerim?k={pid}&hata=" + quote(f"İzin talebiniz birim amiriniz {p['sorumlu_ad'] or ''} tarafından açılır."), 303)
    geri = f"/izinlerim?k={pid}" if (pid == u["personel_id"] or amiri or form.get("geri") == "izinlerim") else f"/personel/{pid}"
    tur = form.get("tur") if form.get("tur") in IZIN_TURLERI else "yillik"
    bas, bit = tarih_(form.get("baslangic")), tarih_(form.get("bitis"))
    if not bas or not bit or bit < bas:
        return RedirectResponse(geri + ("&" if "?" in geri else "?") + "hata=" + quote("Başlangıç ve bitiş tarihlerini kontrol edin."), 303)
    gun = sayi_(form.get("gun")) or ih.is_gunu(bas, bit, tatiller())
    if gun <= 0:
        return RedirectResponse(geri + ("&" if "?" in geri else "?") + "hata=" + quote("Seçilen aralıkta iş günü yok."), 303)
    if tur == "yillik" and gun > o["kullanilabilir"] and not request.state.yetki["asistan"]:
        return RedirectResponse(geri + ("&" if "?" in geri else "?") + "hata=" + quote(f"Kullanılabilir izniniz {o['kullanilabilir']:g} gün; {gun:g} gün talep edilemez. Sekreteryayla görüşün."), 303)
    cakisma = q1("""SELECT baslangic FROM izin WHERE personel_id=%s AND durum NOT IN ('reddedildi','iptal') AND bitis IS NOT NULL
                    AND baslangic <= %s AND bitis >= %s LIMIT 1""", (pid, bit, bas))
    if cakisma:
        return RedirectResponse(geri + ("&" if "?" in geri else "?") + "hata=" + quote("Bu tarihlerde başka bir izin kaydı var."), 303)
    # Talebi birim amiri açtıysa birim onayı verilmiş sayılır; birim sorumlusu yoksa (birim amirleri, müdür) doğrudan asistana gider
    if p["kademe"] == "mudur" or mudur_mu(p["id"]):
        durum = "mudur"                   # Bölge Müdürü kendi iznini sistemde kendisi onaylar; evrak Yönetim Kuruluna imzaya çıkar
    elif p["birim_sorumlusu_id"] and not amiri and not mudur_mu(p["birim_sorumlusu_id"]):
        durum = "birim"                   # birim amiri onaylayacak (amiri Bölge Müdürüyse bu aşama atlanır)
    else:
        durum = "mudur"                   # amiri açtıysa ya da kişi birim amiriyse doğrudan Bölge Müdürüne
    with pool.connection() as con:
        iid = con.execute("""INSERT INTO izin (personel_id, tur, baslangic, bitis, gun, cikis_saati, donus_saati, neden, izin_adresi,
                             izin_telefonu, durum, talep_eden, talep_eden_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                          (pid, tur, bas, bit, gun, form.get("cikis_saati") or None, form.get("donus_saati") or None,
                           (form.get("neden") or "").strip() or None, (form.get("izin_adresi") or "").strip() or None,
                           (form.get("izin_telefonu") or "").strip() or None, durum, u["ad_soyad"], u["id"])).fetchone()["id"]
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
    if not (kendi or sorumlu or y["asistan"] or y["mudur"] or y.get("sekreterya")):
        raise HTTPException(403, "Bu izin kaydını görme yetkiniz yok.")
    return i, kendi, sorumlu


@router.get("/izin/onay", response_class=HTMLResponse)
def izin_onay(request: Request):
    yetki(request, "izin_onay", "mudur", "sekreterya")
    u, y = u_(request), request.state.yetki
    temel = """SELECT i.*, p.ad_soyad, p.gorev FROM izin i JOIN personel p ON p.id=i.personel_id WHERE """
    kuyruk = {
        "birim": q(temel + "i.durum='birim' AND p.birim_sorumlusu_id=%s ORDER BY i.talep_zamani", (u["personel_id"],)) if y["birim_onay"] else [],
        "mudur": q(temel + "i.durum IN ('mudur','asistan') ORDER BY i.talep_zamani") if y["mudur"] else [],
        "evrak": q(temel + "i.durum='evrak' ORDER BY i.talep_zamani") if y["sekreterya"] else [],
        "yk": q(temel + "i.durum='yk' ORDER BY i.talep_zamani") if y["sekreterya"] or y["mudur"] else [],
        "surecte": q(temel + "i.durum IN ('birim','mudur','asistan','yk','evrak') ORDER BY i.talep_zamani") if y["sekreterya"] or y["mudur"] else [],
    }
    son = q(temel + "i.durum IN ('onaylandi','reddedildi') AND i.kaynak='sistem' ORDER BY coalesce(i.evrak_zamani, i.mudur_zamani, i.talep_zamani) DESC LIMIT 15") \
        if y["sekreterya"] or y["mudur"] else []
    return sayfa(request, "izin_onay.html", kuyruk=kuyruk, son=son, aktif="izin_onay")


@router.get("/izin/{iid}", response_class=HTMLResponse)
def izin_detay(request: Request, iid: int):
    i, kendi, sorumlu = izin_getir(request, iid)
    p, o = personel_durumu(i["personel_id"])
    hareketler = q("SELECT * FROM izin_hareket WHERE izin_id=%s ORDER BY zaman", (iid,))
    return sayfa(request, "izin_detay.html", i=i, p=p, o=o, kendi=kendi, sorumlu=sorumlu, hareketler=hareketler, yuklenebilir=evrak_yuklenebilir(i),
                 iptal_yetkisi=iptal_edebilir(i, u_(request), request.state.yetki),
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
        mudur_kendi = kendi and y["mudur"] and islem == "mudur_onay"
        if kendi and islem not in ("iptal",) and not mudur_kendi:
            return RedirectResponse(f"/izin/{iid}?hata=" + quote("Kendi izin talebinizi onaylayamazsınız."), 303)
        if islem in ("birim_uygun", "birim_red") and i["durum"] == "birim" and (sorumlu or y["yonetici"]):
            if islem == "birim_uygun" and y["mudur"]:
                # Birim onayını Bölge Müdürü veriyorsa tek onay yeterli: doğrudan sekreteryaya
                con.execute("UPDATE izin SET durum='evrak', birim_onaylayan=%s, birim_zamani=now(), mudur_onaylayan=%s, mudur_zamani=now() WHERE id=%s",
                            (kim, kim, iid))
                yeni, log = "evrak", "Bölge Müdürü onayladı (tek onay); imzalı evrak için sekreteryaya düştü"
            elif islem == "birim_uygun":
                con.execute("UPDATE izin SET durum='mudur', birim_onaylayan=%s, birim_zamani=now() WHERE id=%s", (kim, iid))
                yeni, log = "mudur", "Birim amiri: Uygundur"
            else:
                con.execute("UPDATE izin SET durum='reddedildi', birim_onaylayan=%s, birim_zamani=now(), red_nedeni=%s WHERE id=%s", (kim, not_ or None, iid))
                yeni, log = "reddedildi", "Birim amiri: Uygun değildir"
        elif islem in ("mudur_onay", "mudur_red") and i["durum"] in ("mudur", "asistan") and y["mudur"]:
            if islem == "mudur_onay":
                hedef = "yk" if (i["kademe"] == "mudur" or mudur_mu(i["personel_id"])) else "evrak"
                con.execute("UPDATE izin SET durum=%s, mudur_onaylayan=%s, mudur_zamani=now() WHERE id=%s", (hedef, kim, iid))
                yeni, log = hedef, ("Bölge Müdürü kendi iznini sistemde onayladı; evrak Yönetim Kurulu imzasına çıkacak" if hedef == "yk"
                                    else "Bölge Müdürü onayladı; imzalı evrak için sekreteryaya düştü")
            else:
                con.execute("UPDATE izin SET durum='reddedildi', mudur_onaylayan=%s, mudur_zamani=now(), red_nedeni=%s WHERE id=%s", (kim, not_ or None, iid))
                yeni, log = "reddedildi", "Bölge Müdürü: Uygun değildir"
        elif islem in ("evrak_tamam", "yk_onay") and i["durum"] in ("evrak", "yk") and y["sekreterya"]:
            if not q1("SELECT 1 AS x FROM belge WHERE tablo='izin' AND kayit_id=%s", (iid,)):
                return RedirectResponse(f"/izin/{iid}?hata=" + quote("Önce imzalı evrakı tarayıp yükleyin; sonra onayı tamamlayın.") + "#belgeler", 303)
            karar = (form.get("karar") or "").strip()
            con.execute("UPDATE izin SET durum='onaylandi', evrak_tamamlayan=%s, evrak_zamani=now() WHERE id=%s", (kim, iid))
            yeni, log = "onaylandi", ("Yönetim Kurulu imzalı evrakı yüklendi, izin onaylandı" if i["durum"] == "yk" else "İmzalı evrak yüklendi, izin onaylandı")
            not_ = " · ".join(x for x in (karar and f"Karar: {karar}", not_) if x)
        elif islem == "yk_red" and i["durum"] == "yk" and y["sekreterya"]:
            con.execute("UPDATE izin SET durum='reddedildi', red_nedeni=%s WHERE id=%s", (("Yönetim Kurulu: " + not_) if not_ else "Yönetim Kurulu uygun görmedi", iid))
            yeni, log = "reddedildi", "Yönetim Kurulu uygun görmedi"
        elif islem == "iptal" and i["durum"] not in ("reddedildi", "iptal") and iptal_edebilir(i, u, y):
            if q1("SELECT 1 AS x FROM belge WHERE tablo='izin' AND kayit_id=%s", (iid,)):
                return RedirectResponse(f"/izin/{iid}?hata=" + quote("Bu izne yüklenmiş evrak var. İptal için önce yüklenen evraklar sistemden silinmelidir (Belgeler bölümü).") + "#belgeler", 303)
            if not not_:
                return RedirectResponse(f"/izin/{iid}?hata=" + quote("İptal gerekçesi yazılmalı."), 303)
            con.execute("UPDATE izin SET durum='iptal', red_nedeni=%s WHERE id=%s", ("İptal: " + not_, iid))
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
    geri = f"/izin-evrak?p={i['personel_id']}#i{iid}" if form.get("geri") == "evrak" else f"/izin/{iid}#belgeler"
    if not evrak_yuklenebilir(i):
        ayr0 = "&" if "?" in geri.split("#")[0] else "?"
        return RedirectResponse(geri.replace("#", f"{ayr0}hata=" + quote("Bölge Müdürü bu izni sistemden onaylamadan evrak yüklenemez.") + "#", 1), 303)
    ayr = "&" if "?" in geri.split("#")[0] else "?"
    onaylandi = False
    dosyalar = [d for d in form.getlist("dosya") if getattr(d, "filename", None)]
    if not dosyalar:
        return RedirectResponse(geri.replace("#", f"{ayr}hata=" + quote("Dosya seçilmedi.") + "#", 1), 303)
    for d in dosyalar:
        tur = form.get("evrak_turu") if form.get("evrak_turu") in EVRAK_TURU else "form"
        hata = belge_kaydet("izin", iid, d, form.get("aciklama") or EVRAK_TURU[tur], kim, tur)
        if hata:
            return RedirectResponse(geri.replace("#", f"{ayr}hata=" + quote(f"{d.filename}: {hata}") + "#", 1), 303)
    with pool.connection() as con:
        hareket(con, iid, kim, f"{len(dosyalar)} belge yüklendi", form.get("aciklama"))
        if form.get("onayla") == "on" and i["durum"] in ("evrak", "yk"):
            con.execute("UPDATE izin SET durum='onaylandi', evrak_tamamlayan=%s, evrak_zamani=now() WHERE id=%s", (kim, iid))
            hareket(con, iid, kim, "İmzalı evrak yüklendi, izin onaylandı")
            onaylandi = True
    if onaylandi:
        izin_bildir(iid)
    return RedirectResponse(geri.replace("#", f"{ayr}tamam=" + quote(f"{len(dosyalar)} belge yüklendi." + (" İzin onaylandı." if onaylandi else "")) + "#", 1), 303)


@router.get("/izin-evrak", response_class=HTMLResponse)
def izin_evrak(request: Request):
    """Evrak kayıt: personel seçilir, her iznin yanına imzalı evrak yüklenir."""
    yetki(request, "asistan")
    tum = personel_listesi(False)
    gruplar = {}
    for r in tum:
        if r["aktif"]:
            gruplar.setdefault(r["birim"] or "Birimi belirtilmemiş", []).append(r)
    pid = request.query_params.get("p")
    p = izinler = None
    belge_map = {}
    if pid and pid.isdigit():
        p, _ = personel_durumu(int(pid))
        izinler = q("SELECT * FROM izin WHERE personel_id=%s AND durum <> 'iptal' ORDER BY baslangic DESC", (p["id"],))
        ids = [i["id"] for i in izinler]
        if ids:
            for b in q("SELECT * FROM belge WHERE tablo='izin' AND kayit_id = ANY(%s) ORDER BY yukleme", (ids,)):
                belge_map.setdefault(b["kayit_id"], []).append(b)
    sayac = {r["personel_id"]: r for r in q("""SELECT i.personel_id, count(*) AS izin,
                 count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM belge b WHERE b.tablo='izin' AND b.kayit_id=i.id)) AS evraksiz
                 FROM izin i WHERE i.durum='onaylandi' GROUP BY 1""")}
    return sayfa(request, "izin_evrak.html", gruplar=sorted(gruplar.items()), p=p, izinler=izinler, belge_map=belge_map, sayac=sayac,
                 ayrilanlar=[r for r in tum if not r["aktif"]], aktif="izin_evrak",
                 hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


def form_sablonu(kod: str) -> dict:
    r = q1("SELECT * FROM form_sablon WHERE kod=%s AND surum >= %s ORDER BY zaman DESC, id DESC LIMIT 1", (kod, izin_form.SABLON_SURUM))
    return r or {"html": izin_form.VARSAYILAN[kod], "kaydeden": None, "zaman": None, "id": None}


def _sayi(v) -> str:
    return "" if v is None else f"{float(v):g}".replace(".", ",")


def bolge_muduru() -> dict:
    """İmza bloğu için Bölge Müdürü: kademesi 'mudur' olan aktif personel; yoksa ayarlardaki ad."""
    m = q1("SELECT ad_soyad, gorev FROM personel WHERE kademe='mudur' AND aktif ORDER BY id LIMIT 1")
    return {"ad": (m or {}).get("ad_soyad") or ayar("mudur_adi"), "gorev": (m or {}).get("gorev") or ayar("mudur_unvan") or "Bölge Müdürü"}


def form_degerleri(i: dict, p: dict, dagilim: list, asan: float, donus) -> dict:
    t = lambda d: d.strftime("%d.%m.%Y") if d else ""  # noqa: E731
    mudur_izni = p.get("kademe") == "mudur"
    red_birimde = i["durum"] == "reddedildi" and i.get("birim_zamani") and not i.get("mudur_zamani")
    mudur_gecti = i["durum"] in ("evrak", "onaylandi") or (i["durum"] == "reddedildi" and i.get("mudur_zamani"))
    amir = q1("SELECT ad_soyad, gorev, kademe FROM personel WHERE id=%s", (p["birim_sorumlusu_id"],)) if p.get("birim_sorumlusu_id") else None
    # Birim amiri imzası yalnız birim amirine bağlı personelde; birim amirlerinin (ya da amiri müdür olanların) formunda yalnız Bölge Müdürü imzalar
    amir_var = bool(amir) and amir["kademe"] != "mudur" and p.get("kademe") == "personel" and not mudur_mu(p.get("birim_sorumlusu_id"))
    if mudur_izni:
        amir_imza = ""
        mudur_imza = izin_form.imza_blogu("ONAY — YÖNETİM KURULU BAŞKANI", "", "", i["durum"] == "onaylandi", i["durum"] == "reddedildi", son=True)
    else:
        amir_imza = izin_form.imza_blogu("UYGUN GÖRÜŞ — BİRİM AMİRİ", amir["ad_soyad"], amir["gorev"] or "",
                                         bool(i.get("birim_zamani")) and not red_birimde, bool(red_birimde)) if amir_var else ""
        m = bolge_muduru()
        mudur_imza = izin_form.imza_blogu("ONAY — BÖLGE MÜDÜRÜ", m["ad"], m["gorev"], bool(mudur_gecti) and i["durum"] != "reddedildi",
                                          i["durum"] == "reddedildi" and bool(i.get("mudur_zamani")), son=True)
    return {
        "tarih": t(i.get("talep_zamani") or i["baslangic"]), "tc_no": p.get("tc_no"), "ad_soyad": i["ad_soyad"], "gorev": p.get("gorev"),
        "birim": p.get("birim"), "izin_turu": IZIN_TURLERI[i["tur"]].lower(), "izin_yillari": ", ".join(r["yil"] for r in dagilim if r["kullanilacak"]),
        "baslangic": t(i["baslangic"]), "bitis": t(i["bitis"] or i["baslangic"]), "gun": _sayi(i["gun"]), "donus": t(donus),
        "izin_adresi": i.get("izin_adresi") or p.get("adres"), "izin_telefonu": i.get("izin_telefonu") or p.get("telefon"),
        "neden": i.get("neden"), "cikis_saati": str(i["cikis_saati"])[:5] if i.get("cikis_saati") else "",
        "donus_saati": str(i["donus_saati"])[:5] if i.get("donus_saati") else "",
        "hitap": "YÖNETİM KURULU BAŞKANLIĞI’NA" if mudur_izni else "BÖLGE MÜDÜRLÜĞÜ’NE",
        "izin_bilgisi": izin_form.yil_tablosu(dagilim, asan, _sayi), "amir_imza": amir_imza, "mudur_imza": mudur_imza,
        "form_adi": "Yıllık İzin Talep Formu (FR.27)" if i["tur"] == "yillik" else "Mazeret İzin Formu (FR.28)",
        "evrak_sayi": i.get("evrak_sayi"),
    }


def _form_yazdir(request: Request, iid: int, kod: str | None = None):
    i, _, _ = izin_getir(request, iid)
    p, o = personel_durumu(i["personel_id"])
    onceki = kullanilan_onceki(p, haric_id=iid)
    dagilim, asan = ih.yil_dagilimi(p, onceki, float(i["gun"]) if i["tur"] == "yillik" else 0)
    donus = ih.ise_donus(i["bitis"] or i["baslangic"], tatiller())
    kod = kod or ("fr27" if i["tur"] == "yillik" else "fr28")
    govde = izin_form.doldur(form_sablonu(kod)["html"], form_degerleri(i, p, dagilim, asan, donus))
    return tpl.TemplateResponse(request, "form_yazdir.html", {"govde": govde, "baslik": f"{izin_form.FORM_ADLARI[kod]} – {i['ad_soyad']}",
                                                              "duzenle": request.state.yetki.get("asistan"), "kod": kod})


@router.get("/izin/{iid}/dilekce", response_class=HTMLResponse)
def izin_dilekce(request: Request, iid: int):
    return _form_yazdir(request, iid, "dilekce")


@router.get("/izin/{iid}/onyazi")
def izin_onyazi_eski(iid: int):
    return RedirectResponse(f"/izin/{iid}/dilekce", 303)


@router.get("/izin/{iid}/form", response_class=HTMLResponse)
def izin_formu(request: Request, iid: int):
    return _form_yazdir(request, iid)


# ---------- form şablonu düzenleyici ----------
@router.get("/izin-formlari", response_class=HTMLResponse)
def izin_formlari(request: Request):
    yetki(request, "asistan")
    kod = request.query_params.get("kod") if request.query_params.get("kod") in izin_form.VARSAYILAN else "fr27"
    surumler = q("SELECT id, kaydeden, zaman, surum FROM form_sablon WHERE kod=%s ORDER BY zaman DESC, id DESC LIMIT 15", (kod,))
    return sayfa(request, "izin_formlari.html", kod=kod, sablon=form_sablonu(kod), surumler=surumler, alanlar=izin_form.ALANLAR,
                 form_adlari=izin_form.FORM_ADLARI, guncel_surum=izin_form.SABLON_SURUM,
                 aktif="izin_formlari", tamam=request.query_params.get("tamam"), hata=request.query_params.get("hata"))


@router.post("/izin-formlari/kaydet")
async def izin_formlari_kaydet(request: Request):
    yetki(request, "asistan")
    f = await request.form()
    kod = f.get("kod")
    if kod not in izin_form.VARSAYILAN:
        raise HTTPException(400)
    if f.get("islem") == "varsayilan":
        h, mesaj = izin_form.VARSAYILAN[kod], "Özgün forma dönüldü."
    elif f.get("surum"):
        r = q1("SELECT html FROM form_sablon WHERE id=%s AND kod=%s", (int(f["surum"]), kod))
        h, mesaj = (r["html"] if r else None), "Seçilen sürüm geri yüklendi."
    else:
        h, mesaj = izin_form.temizle(f.get("html") or ""), "Form kaydedildi; yeni formlar bu düzenle çıkacak."
    if not h or len(h) > 200_000:
        return RedirectResponse(f"/izin-formlari?kod={kod}&hata=" + quote("Form boş ya da çok büyük."), 303)
    with pool.connection() as con:
        con.execute("INSERT INTO form_sablon (kod, html, kaydeden, surum) VALUES (%s,%s,%s,%s)", (kod, h, u_(request)["ad_soyad"], izin_form.SABLON_SURUM))
    return RedirectResponse(f"/izin-formlari?kod={kod}&tamam=" + quote(mesaj), 303)


@router.get("/izin-formlari/onizleme", response_class=HTMLResponse)
def izin_formlari_onizleme(request: Request, kod: str = "fr27"):
    """Son kaydedilen şablonu, o türdeki en son izin kaydıyla (yoksa örnek değerlerle) gösterir."""
    yetki(request, "asistan")
    kod = kod if kod in izin_form.VARSAYILAN else "fr27"
    son = q1("SELECT id FROM izin WHERE tur=%s ORDER BY id DESC LIMIT 1", ("mazeret" if kod == "fr28" else "yillik",))
    if son:
        return RedirectResponse(f"/izin/{son['id']}/{'dilekce' if kod == 'dilekce' else 'form'}", 303)
    ornek = {k: f"[{v}]" for k, v in izin_form.ALANLAR.items()}
    ornek.update(hitap="BÖLGE MÜDÜRLÜĞÜ’NE", amir_imza=izin_form.imza_blogu("BİRİM AMİRİ", "[Birim amiri]", "[Görevi]", False, False),
                 mudur_imza=izin_form.imza_blogu("BÖLGE MÜDÜRÜ", "[Bölge Müdürü]", "[Görevi]", False, False),
                 izin_bilgisi=izin_form.yil_tablosu([{"yil": "2025–2026", "sure": 14, "kullanilacak": 5, "kalan": 9}], 0, _sayi))
    return tpl.TemplateResponse(request, "form_yazdir.html", {"govde": izin_form.doldur(form_sablonu(kod)["html"], ornek),
                                                              "baslik": f"{izin_form.FORM_ADLARI[kod]} örnek", "duzenle": True, "kod": kod})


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
    # İzin evrakını yalnız Bölge Müdürü silebilir; sözleşme belgelerini sözleşme yetkilisi
    yetki(request, "mudur" if b["tablo"] == "izin" else "sozlesme")
    tam = os.path.realpath(os.path.join(BELGE_DIZINI, b["yol"]))
    if tam.startswith(os.path.realpath(BELGE_DIZINI)) and os.path.exists(tam):
        os.remove(tam)
    with pool.connection() as con:
        con.execute("DELETE FROM belge WHERE id=%s", (bid,))
        if b["tablo"] == "izin":
            hareket(con, b["kayit_id"], u_(request)["ad_soyad"], "Evrak silindi", f"{b['dosya_adi']} ({b['yukleme']:%d.%m.%Y %H:%M} yüklenmişti)")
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
                        (SELECT coalesce(sum(gun),0) FROM izin i WHERE i.personel_id=p.id AND i.tur='yillik' AND i.durum IN ('birim','asistan','mudur','yk','evrak')) bek,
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
    durum = request.query_params.get("durum") or ("tumu" if request.query_params.get("tumu") == "1" else "aktif")
    tum = personel_listesi(False)
    say = {"aktif": sum(1 for r in tum if r["aktif"]), "ayrilan": sum(1 for r in tum if not r["aktif"]), "tumu": len(tum)}
    rows = [r for r in tum if durum == "tumu" or (durum == "aktif") == bool(r["aktif"])]
    if request.query_params.get("birim"):
        rows = [r for r in rows if r["birim"] == request.query_params["birim"]]
    return sayfa(request, "personel_liste.html", rows=rows, durum=durum, say=say, aktif="personel",
                 hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


def birim_listesi(sadece_aktif: bool = True):
    return q(f"""SELECT b.*, (SELECT count(*) FROM personel p WHERE p.birim=b.ad AND p.aktif) AS kisi,
                       (SELECT string_agg(p.ad_soyad, ', ' ORDER BY p.ad_soyad) FROM personel p WHERE p.birim=b.ad AND p.aktif AND p.kademe<>'personel') AS amirler
                FROM birim b {'WHERE b.aktif' if sadece_aktif else ''} ORDER BY b.sira, b.ad""")


@router.get("/birimler", response_class=HTMLResponse)
def birimler(request: Request):
    yetki(request, "personel")
    return sayfa(request, "birimler.html", rows=birim_listesi(False), aktif="birimler",
                 hata=request.query_params.get("hata"), tamam=request.query_params.get("tamam"))


@router.post("/birimler/kaydet")
async def birim_kaydet(request: Request):
    yetki(request, "personel")
    f = await request.form()
    ad = (f.get("ad") or "").strip()
    bid = int(f["id"]) if f.get("id") else None
    if not ad:
        return RedirectResponse("/birimler?hata=" + quote("Birim adı boş olamaz."), 303)
    with pool.connection() as con:
        if con.execute("SELECT 1 FROM birim WHERE lower(ad)=lower(%s) AND id IS DISTINCT FROM %s", (ad, bid)).fetchone():
            return RedirectResponse("/birimler?hata=" + quote(f"'{ad}' adlı birim zaten var."), 303)
        if bid:
            eski = con.execute("SELECT ad FROM birim WHERE id=%s", (bid,)).fetchone()["ad"]
            con.execute("UPDATE birim SET ad=%s, sira=%s, aktif=%s WHERE id=%s", (ad, int(f.get("sira") or 0), f.get("aktif") == "on", bid))
            con.execute("UPDATE personel SET birim=%s WHERE birim=%s", (ad, eski))   # yeniden adlandırma personele de yansır
        else:
            con.execute("INSERT INTO birim (ad, sira) VALUES (%s, %s)", (ad, int(f.get("sira") or 0) or 50))
    return RedirectResponse("/birimler?tamam=" + quote("Kaydedildi."), 303)


@router.post("/birimler/{bid}/sil")
def birim_sil(request: Request, bid: int):
    yetki(request, "personel")
    b = q1("SELECT b.ad, (SELECT count(*) FROM personel p WHERE p.birim=b.ad) AS n FROM birim b WHERE b.id=%s", (bid,))
    if b and b["n"]:
        return RedirectResponse("/birimler?hata=" + quote(f"'{b['ad']}' biriminde {b['n']} personel var; önce personelin birimini değiştirin ya da birimi pasif yapın."), 303)
    with pool.connection() as con:
        con.execute("DELETE FROM birim WHERE id=%s", (bid,))
    return RedirectResponse("/birimler", 303)


TALEP_ACAN_METIN = {"amir": "Birim amiri açar", "kendisi": "Kendisi açar"}
ROL_METIN = {"personel": "Personel", "birim_amiri": "Birim amiri", "mudur": "Bölge müdürü"}  # sekreterya hesaptan gelir


@router.get("/personel/birim-sablon.xlsx")
def birim_sablon(request: Request):
    """Personel listesi ve mevcut birim yapısıyla doldurulmuş, açılır listeli Excel şablonu (TC kimlik no içermez)."""
    yetki(request, "personel")
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    from fastapi.responses import StreamingResponse
    asistanlar = {r["personel_id"] for r in q("SELECT personel_id FROM kullanici WHERE izin_rol='asistan' AND personel_id IS NOT NULL")}
    rows = q("""SELECT p.*, s.ad_soyad AS amir FROM personel p LEFT JOIN personel s ON s.id=p.birim_sorumlusu_id
                WHERE p.aktif ORDER BY p.ad_soyad""")
    birim_adlari = [b["ad"] for b in birim_listesi()]
    F = "Arial"
    wb = Workbook(); ws = wb.active; ws.title = "Personel"
    bas = ["Sıra", "Ad Soyad", "İşe Giriş", "Görev / Unvan", "Birim", "Birim amiri mi?", "Bağlı olduğu birim amiri",
           "İzin akışındaki rolü", "İzin talebini kim açar", "E-posta"]
    gen = [6, 26, 12, 26, 30, 14, 26, 20, 22, 30]
    ince = Side(style="thin", color="BFC5BF"); kenar = Border(left=ince, right=ince, top=ince, bottom=ince)
    ws["A1"] = "ARSİN OSB – PERSONEL BİRİM YAPISI"; ws["A1"].font = Font(name=F, bold=True, size=13)
    ws["A2"] = f"Portaldan indirildi: {date.today():%d.%m.%Y}. Sarı hücreleri açılır listelerden seçin; doldurup Personel sayfasından geri yükleyin."
    ws["A2"].font = Font(name=F, italic=True, size=9, color="555555")
    for i, (h, w) in enumerate(zip(bas, gen), 1):
        c = ws.cell(4, i, h); c.font = Font(name=F, bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1F4E46")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); c.border = kenar
        ws.column_dimensions[c.column_letter].width = w
    ws.row_dimensions[4].height = 32
    sari = PatternFill("solid", fgColor="FFF2B3")
    ilk, son = 5, 4 + len(rows)
    for n, p in enumerate(rows, 1):
        r = 4 + n
        rol = "Sekreterya" if p["id"] in asistanlar else ROL_METIN[p["kademe"]]
        vals = [n, p["ad_soyad"], p["ise_giris"], p["gorev"], p["birim"], "Evet" if p["kademe"] != "personel" else "Hayır",
                p["amir"], rol, TALEP_ACAN_METIN[p["talep_acan"]], p["eposta"]]
        for i, v in enumerate(vals, 1):
            c = ws.cell(r, i, v); c.font = Font(name=F, size=10); c.border = kenar
            if i >= 4:
                c.fill = sari
        ws.cell(r, 3).number_format = "dd.mm.yyyy"
    ws.freeze_panes = "C5"; ws.auto_filter.ref = f"A4:J{max(son, 5)}"
    bs = wb.create_sheet("Birimler")
    bs["A1"] = "Birim adı"; bs["A1"].font = Font(name=F, bold=True); bs.column_dimensions["A"].width = 40
    bs["B1"] = "Yeni birim eklemek için listenin altına yazın (en çok 60 satır)."; bs["B1"].font = Font(name=F, italic=True, size=9, color="555555")
    for i, ad in enumerate(birim_adlari, 2):
        bs.cell(i, 1, ad).font = Font(name=F, size=10)
    hucre = f"{ilk}:{max(son, ilk)}"
    a, b = hucre.split(":")
    for kol, formul in (("E", "=Birimler!$A$2:$A$61"), ("F", '"Evet,Hayır"'), ("G", f"=$B${ilk}:$B${max(son, ilk)}"),
                        ("H", '"Personel,Birim amiri,Sekreterya,Bölge müdürü"'), ("I", '"Birim amiri açar,Kendisi açar"')):
        dv = DataValidation(type="list", formula1=formul, allow_blank=True, showErrorMessage=kol != "E",
                            errorTitle="Listeden seçin", error="Lütfen listedeki değerlerden birini seçin.")
        dv.add(f"{kol}{a}:{kol}{b}"); ws.add_data_validation(dv)
    ac = wb.create_sheet("Nasıl doldurulur"); ac.column_dimensions["A"].width = 30; ac.column_dimensions["B"].width = 95
    for i, (k, v) in enumerate([
        ("Birim", "Birimler sayfasındaki listeden seçilir. Yeni birim gerekiyorsa önce Birimler sayfasına ekleyin."),
        ("Birim amiri mi?", "Başka personelin iznini ilk onaylayan / talebini açan kişiyse 'Evet'."),
        ("Bağlı olduğu birim amiri", "Kişinin bağlı olduğu amir. Birim amirleri ve Bölge Müdürü için boş bırakın."),
        ("İzin akışındaki rolü", "Personel / Birim amiri / Sekreterya / Bölge müdürü. Bölge müdürünün izni Yönetim Kurulu onayına gider. Sekreterya onaylamaz; imzalı evrakı yükler."),
        ("İzin talebini kim açar", "Birim amiri açar: saha personeli (talebi amiri açar). Kendisi açar: talebini kendisi açar, amirinin onayına gider."),
        ("E-posta", "Bildirimler için. Boş bırakılabilir."),
        ("Güvenlik", "Bu dosyada TC kimlik numarası yoktur. Yine de kişisel veri içerir; işiniz bitince silin."),
    ], 1):
        ac.cell(i, 1, k).font = Font(name=F, bold=True, size=10)
        c = ac.cell(i, 2, v); c.font = Font(name=F, size=10); c.alignment = Alignment(wrap_text=True, vertical="top")
    bio = io.BytesIO(); wb.save(bio); bio.seek(0)
    return StreamingResponse(bio, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="arsin-birim-yapisi-{date.today():%Y%m%d}.xlsx"'})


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
    yeni_birim = 0
    if "Birimler" in wb.sheetnames:
        with pool.connection() as con:
            for (ad, *_) in wb["Birimler"].iter_rows(min_row=2, values_only=True):
                if ad and str(ad).strip():
                    yeni_birim += con.execute("INSERT INTO birim (ad, sira) VALUES (%s, 50) ON CONFLICT (ad) DO NOTHING", (str(ad).strip(),)).rowcount
    k_acan = kol("İzin talebini kim açar")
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
            acan = (deger(r, k_acan) or "").lower()
            talep_acan = ("amir" if "amir" in acan else "kendisi") if acan else ("amir" if amir_id and kademe == "personel" else "kendisi")
            if not amir_id:
                talep_acan = "kendisi"
            birim_ad = deger(r, k_birim)
            if birim_ad:
                con.execute("INSERT INTO birim (ad, sira) VALUES (%s, 50) ON CONFLICT (ad) DO NOTHING", (birim_ad,))
            con.execute("""UPDATE personel SET talep_acan=%s WHERE id=%s""", (talep_acan, p["id"]))
            con.execute("""UPDATE personel SET gorev=coalesce(%s, gorev), birim=coalesce(%s, birim), eposta=coalesce(%s, eposta),
                           kademe=%s, birim_sorumlusu_id=%s WHERE id=%s""",
                        (deger(r, k_gorev), deger(r, k_birim), deger(r, k_eposta), kademe,
                         amir["id"] if amir and amir["id"] != p["id"] else None, p["id"]))
            islenen += 1
    mesaj = f"{islenen} personelin birim bilgisi güncellendi." + (f" {yeni_birim} yeni birim eklendi." if yeni_birim else "")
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
    return sayfa(request, "personel_duzenle.html", p={"aktif": True, "izin_duzeltme": 0}, tumu=q("SELECT id, ad_soyad FROM personel WHERE aktif ORDER BY ad_soyad"),
                 birimler=birim_listesi(), aktif="personel")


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
    return sayfa(request, "personel_duzenle.html", p=p, tumu=q("SELECT id, ad_soyad FROM personel WHERE aktif AND id<>%s ORDER BY ad_soyad", (pid,)),
                 birimler=birim_listesi(), aktif="personel")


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
    if (bit or bas) >= date.today():
        hata = "Elle yalnız geçmiş tarihli (kâğıtta onaylanmış) izin işlenebilir. Bugün ve sonrası için sistemden talep açılmalı; Bölge Müdürü onayından sonra evrak yüklenir."
        return RedirectResponse((f"/izin-evrak?p={pid}&hata=" if f.get("geri") == "evrak" else f"/personel/{pid}?hata=") + quote(hata), 303)
    kim = u_(request)["ad_soyad"]
    with pool.connection() as con:
        iid = con.execute("""INSERT INTO izin (personel_id, tur, baslangic, bitis, gun, neden, durum, kaynak, talep_eden, mudur_onaylayan, mudur_zamani)
                             VALUES (%s,%s,%s,%s,%s,%s,'onaylandi','elle giriş',%s,%s,now()) RETURNING id""",
                          (pid, tur, bas, bit, gun, (f.get("neden") or "").strip() or None, kim, f"{kim} (elle giriş)")).fetchone()["id"]
        hareket(con, iid, kim, "Onaylı izin elle işlendi")
    if f.get("geri") == "evrak":
        return RedirectResponse(f"/izin-evrak?p={pid}&tamam=" + quote("İzin kaydı eklendi; evrakını yükleyebilirsiniz.") + f"#i{iid}", 303)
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
    if y.get("sekreterya"):
        o["evrak"] = q1("SELECT count(*) AS n FROM izin WHERE durum='evrak'")["n"]
    if y.get("mudur") or y.get("asistan"):
        o["mudur"] = q1("SELECT count(*) AS n FROM izin WHERE durum IN ('mudur','asistan')")["n"]
    if y.get("asistan"):
        o["yk"] = q1("SELECT count(*) AS n FROM izin WHERE durum='yk'")["n"]
    if y.get("personel"):
        o["izinde"] = q("""SELECT p.ad_soyad, i.bitis, i.tur FROM izin i JOIN personel p ON p.id=i.personel_id WHERE i.durum='onaylandi'
                           AND i.baslangic <= current_date AND coalesce(i.bitis, i.baslangic) >= current_date ORDER BY p.ad_soyad""")
    if y.get("sozlesme"):
        with pool.connection() as con:
            o["h"] = hatirlatma.ozet(con)
    return o
