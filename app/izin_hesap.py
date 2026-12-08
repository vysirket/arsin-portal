"""Yıllık izin hesapları (4857 sayılı İş Kanunu md. 53 + OSB uygulaması).

Kıdem yılı başına hak ediş (her işe giriş yıldönümünde hak kazanılır):
  - 1–5. yıllar: 14 gün
  - 6–14. yıllar: 20 gün
  - 15. yıl ve sonrası: 26 gün
  - Hak ediş tarihinde 50 yaşını doldurmuş personel: 26 gün
    (Kanun en az 20 gün der; OSB'nin Excel tablosu 26 gün veriyor, aynı uygulama korunmuştur.)
Kullanılan izin: işe giriş tarihinden sonra başlayan, onaylanmış yıllık izinler.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def yil_ekle(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 Şubat
        return d.replace(year=d.year + n, day=28)


def yas(dogum: date | None, gun: date) -> int | None:
    if not dogum:
        return None
    return gun.year - dogum.year - ((gun.month, gun.day) < (dogum.month, dogum.day))


def yillik_gun(kidem_yili: int, yas_: int | None) -> int:
    if kidem_yili >= 15 or (yas_ is not None and yas_ >= 50):
        return 26
    if kidem_yili >= 6:
        return 20
    return 14


def hak_yillari(ise_giris: date, dogum: date | None, bugun: date | None = None):
    """[(kidem_yili, hak_tarihi, gun)] — bugüne kadar kazanılmış yıllar."""
    bugun = bugun or date.today()
    out, k = [], 1
    while True:
        t = yil_ekle(ise_giris, k)
        if t > bugun:
            break
        out.append((k, t, yillik_gun(k, yas(dogum, t))))
        k += 1
    return out


def sonraki_hak(ise_giris: date, dogum: date | None, bugun: date | None = None):
    bugun = bugun or date.today()
    k = len(hak_yillari(ise_giris, dogum, bugun)) + 1
    t = yil_ekle(ise_giris, k)
    return t, yillik_gun(k, yas(dogum, t))


def ozet(p: dict, kullanilan: float, bekleyen: float = 0, bugun: date | None = None) -> dict:
    """p: personel satırı. kullanilan: onaylı yıllık izin toplamı (işe giriş sonrası)."""
    bugun = bugun or date.today()
    yillar = hak_yillari(p["ise_giris"], p.get("dogum_tarihi"), bugun)
    hak = sum(g for _, _, g in yillar) + float(p.get("izin_duzeltme") or 0)
    nt, ng = sonraki_hak(p["ise_giris"], p.get("dogum_tarihi"), bugun)
    return {
        "kidem": len(yillar), "yas": yas(p.get("dogum_tarihi"), bugun), "hak": hak,
        "kullanilan": float(kullanilan or 0), "bekleyen": float(bekleyen or 0),
        "kalan": hak - float(kullanilan or 0), "kullanilabilir": hak - float(kullanilan or 0) - float(bekleyen or 0),
        "son_yil_gun": yillar[-1][2] if yillar else 0,
        "sonraki_tarih": nt, "sonraki_gun": ng, "sonraki_kalan_gun": (nt - bugun).days,
    }


def yil_dagilimi(p: dict, onceki_kullanilan: float, bu_talep: float, bugun: date | None = None):
    """FR.27 'Sekreterlik' tablosu için: kullanılmış izin en eski yıldan düşülür (FIFO),
    kalan hakkı olan yıllar ve bu talebin o yıllardan nasıl karşılandığı."""
    bugun = bugun or date.today()
    yillar = hak_yillari(p["ise_giris"], p.get("dogum_tarihi"), bugun)
    duzeltme = float(p.get("izin_duzeltme") or 0)
    kalan_kullanilan = float(onceki_kullanilan or 0)
    talep = float(bu_talep or 0)
    satirlar = []
    for i, (k, t, g) in enumerate(yillar):
        hak = g + (duzeltme if i == 0 else 0)
        dus = min(hak, kalan_kullanilan)
        kalan_kullanilan -= dus
        acik = hak - dus
        if acik <= 0:
            continue
        kullan = min(acik, talep)
        talep -= kullan
        satirlar.append({"yil": f"{t.year - 1}–{t.year}", "hak_tarihi": t, "sure": acik, "kullanilacak": kullan, "kalan": acik - kullan})
    return satirlar, talep  # talep > 0 → hakkı aşan kısım


def is_gunu(bas: date, bit: date, tatiller: dict[date, bool]) -> float:
    """Hafta içi günleri sayar; resmi tatiller düşülür, yarım gün tatil (arife) 0,5 sayılır."""
    if not bas or not bit or bit < bas:
        return 0.0
    gun, d = 0.0, bas
    while d <= bit:
        if d.weekday() < 5:
            if d in tatiller:
                gun += 0.5 if tatiller[d] else 0.0
            else:
                gun += 1.0
        d += timedelta(days=1)
    return gun


def ise_donus(bit: date, tatiller: dict[date, bool]) -> date:
    """İzin bitişinden sonraki ilk iş günü."""
    d = bit + timedelta(days=1)
    while d.weekday() >= 5 or (d in tatiller and not tatiller[d]):
        d += timedelta(days=1)
    return d


def sayi(v) -> float:
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    return float(str(v).replace(",", "."))
