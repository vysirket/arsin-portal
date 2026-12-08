"""TCMB döviz satış kuru (https://www.tcmb.gov.tr/kurlar). Sunucunun internete çıkabilmesi gerekir;
ulaşılamazsa None döner ve kur elle girilir."""
from __future__ import annotations

import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from functools import lru_cache


def ayikla(xml: bytes, pb: str) -> float | None:
    kok = ET.fromstring(xml)
    for c in kok.findall("Currency"):
        if c.get("CurrencyCode") == pb:
            deger = (c.findtext("ForexSelling") or "").strip()
            birim = float((c.findtext("Unit") or "1").strip() or 1)
            return round(float(deger) / birim, 4) if deger else None
    return None


@lru_cache(maxsize=512)
def _getir(pb: str, gun: date) -> float | None:
    url = f"https://www.tcmb.gov.tr/kurlar/{gun:%Y%m}/{gun:%d%m%Y}.xml"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ArsinOSB-Portal"}), timeout=6) as r:
            return ayikla(r.read(), pb)
    except Exception:
        return None


def tcmb_kur(pb: str, tarih: date) -> tuple[float, date] | None:
    """İstenen tarihte (tatil/hafta sonu ise geriye doğru en fazla 10 gün) TCMB döviz satış kuru."""
    if pb not in ("USD", "EUR"):
        return None
    tarih = min(tarih, date.today())
    for i in range(10):
        g = tarih - timedelta(days=i)
        if g.weekday() >= 5:
            continue
        k = _getir(pb, g)
        if k:
            return k, g
    return None
