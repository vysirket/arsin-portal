"""Sözleşme kalemlerinin vade tarihleri ve artışlı tutar hesabı (veritabanından bağımsız)."""
from __future__ import annotations

from datetime import date, timedelta

KALEM_TURU = {"ana": "Ana sözleşme bedeli", "bakim": "Yıllık bakım", "servis": "Servis", "lisans": "Lisans / abonelik",
              "kira": "Kira", "diger": "Diğer"}
KALEM_PERIYOT = {"tek": "Tek seferlik", "aylik": "Aylık", "3aylik": "3 aylık", "6aylik": "6 aylık", "yillik": "Yıllık"}
PERIYOT_AY = {"aylik": 1, "3aylik": 3, "6aylik": 6, "yillik": 12}
ARTIS_TURU = {"yok": "Artış yok", "oran": "Sabit oran (%)", "tutar": "Sabit tutar", "elle": "Elle oran (her yıl girilir)",
              "tufe": "TÜFE (yıllık)", "ufe": "ÜFE (yıllık)", "tufe_ufe": "TÜFE + ÜFE ortalaması",
              "doviz_usd": "USD kuruna endeksli", "doviz_eur": "EUR kuruna endeksli"}
ENDEKSLI = ("tufe", "ufe", "tufe_ufe")
DOVIZLI = {"doviz_usd": "USD", "doviz_eur": "EUR"}
SONRADAN = ENDEKSLI + ("elle",) + tuple(DOVIZLI)   # oranı her yıl sonradan girilen artış türleri
PARA_BIRIMI = ("TL", "USD", "EUR")
ODEME_SEKLI = {"havale": "Havale / EFT", "kredi_karti": "Kredi kartı", "nakit": "Nakit", "cek": "Çek / senet",
               "mahsup": "Mahsup", "diger": "Diğer"}


def ay_ekle(d: date, n: int, gun: int | None = None) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    yil, ay = d.year + y, m + 1
    son = (date(yil + (ay == 12), ay % 12 + 1, 1) - timedelta(days=1)).day
    return date(yil, ay, min(gun or d.day, son))


def artis_tarihleri(k: dict, kadar: date) -> list[date]:
    """Kalemin artış tarihleri (ilk artış tarihinden itibaren her yıl), `kadar` dahil."""
    if k["artis_turu"] == "yok":
        return []
    t = k.get("artis_tarihi") or ay_ekle(k["ilk_vade"], 12)
    out = []
    while t <= kadar and len(out) < 100:
        out.append(t)
        t = ay_ekle(t, 12, t.day)
    return out


def artis_aciklama(k: dict) -> str:
    tur, d, ek = k["artis_turu"], k.get("artis_degeri"), k.get("artis_ek")
    if tur == "yok":
        return "Artış yok"
    if tur == "oran":
        return f"Yıllık %{_s(d)}"
    if tur == "tutar":
        return f"Yıllık +{_s(d)}"
    if tur == "elle":
        return "Elle oran" + (f" (tahmin %{_s(d)})" if d else "")
    if tur in DOVIZLI:
        return f"{DOVIZLI[tur]} kuruna endeksli" + (f", baz kur {_s(k.get('artis_baz_kur'))}" if k.get("artis_baz_kur") else "") \
            + (f" (tahmin %{_s(d)})" if d else "")
    metin = ARTIS_TURU[tur] + (f" + {_s(ek)} puan" if ek else "")
    return metin + (f" (tahmin %{_s(d)})" if d else "")


def _s(v) -> str:
    return "" if v is None else f"{float(v):g}".replace(".", ",")


def tutar_hesapla(k: dict, gun: date, gercek: dict[date, dict]) -> tuple[float, bool]:
    """`gun` tarihindeki dönem tutarı. gercek: {artış tarihi: sozlesme_artis satırı}.
    Endeksli kalemde oranı henüz girilmemiş artış varsa tahmini oran kullanılır → (tutar, tahmini=True)."""
    tutar, tahmini = float(k["tutar"]), False
    deg, ek = float(k.get("artis_degeri") or 0), float(k.get("artis_ek") or 0)
    # Planlı artış tarihleri + elle girilmiş (plan dışı) artışlar
    tarihler = sorted(set(artis_tarihleri(k, gun)) | {t for t in gercek if t <= gun})
    for t in tarihler:
        g = gercek.get(t)
        if g:
            if g.get("oran") is not None:
                tutar *= 1 + float(g["oran"]) / 100
            else:
                tutar += float(g.get("tutar") or 0)
        elif k["artis_turu"] == "oran":
            tutar *= 1 + deg / 100
        elif k["artis_turu"] == "tutar":
            tutar += deg
        else:  # endeks / döviz / elle: gerçekleşen oran henüz girilmemiş → tahmini oran
            tutar *= 1 + (deg + (ek if k["artis_turu"] in ENDEKSLI else 0)) / 100
            tahmini = True
    return round(tutar, 2), tahmini


def vade_tarihleri(k: dict, sozlesme_bitis: date | None, bugun: date | None = None) -> list[date]:
    if k["periyot"] == "tek":
        return [k["ilk_vade"]]
    bugun = bugun or date.today()
    son = k.get("son_vade") or sozlesme_bitis or max(ay_ekle(bugun, 12), ay_ekle(k["ilk_vade"], 12))
    adim, gun = PERIYOT_AY[k["periyot"]], k.get("odeme_gunu") or k["ilk_vade"].day
    ilk = ay_ekle(k["ilk_vade"], 0, gun)
    if ilk < k["ilk_vade"]:
        ilk = ay_ekle(ilk, 1, gun)
    out, n = [], 0
    while n < 600:
        t = ay_ekle(ilk, adim * n, gun)
        if t > son:
            break
        out.append(t)
        n += 1
    return out


def bekleyen_endeks(k: dict, gercek: dict[date, dict], bugun: date | None = None, ileri: int = 30) -> list[date]:
    """Endeksli kalemde tarihi gelmiş/yaklaşmış ama gerçekleşen oranı girilmemiş artışlar."""
    if k["artis_turu"] not in SONRADAN:
        return []
    bugun = bugun or date.today()
    return [t for t in artis_tarihleri(k, bugun + timedelta(days=ileri)) if t not in gercek]


def sonraki_artis(k: dict, bugun: date | None = None) -> date | None:
    if k["artis_turu"] == "yok":
        return None
    bugun = bugun or date.today()
    t = k.get("artis_tarihi") or ay_ekle(k["ilk_vade"], 12)
    while t <= bugun:
        t = ay_ekle(t, 12, t.day)
    return t


def doviz_zinciri(baz_kur, kayitlar: list[dict]) -> list[tuple[int, float | None, str]]:
    """Dövize endeksli artışlarda her kaydın oranını bir önceki kura göre hesaplar.
    kayitlar: tarihe göre sıralı, 'id' ve 'kur' içeren satırlar → [(id, oran %, açıklama)]"""
    out, onceki = [], float(baz_kur) if baz_kur else None
    for r in kayitlar:
        kur = float(r["kur"])
        if onceki:
            oran = round((kur / onceki - 1) * 100, 4)
            out.append((r["id"], oran, f"Kur {_k(onceki)} → {_k(kur)} = %{oran:.2f}".replace(".", ",")))
        else:
            out.append((r["id"], 0.0, f"Baz kur {_k(kur)} (önceki kur yok, artış uygulanmadı)"))
        onceki = kur
    return out


def _k(v: float) -> str:
    return f"{v:.4f}".replace(".", ",")
