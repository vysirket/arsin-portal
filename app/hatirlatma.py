"""Sözleşme bitiş ve ödeme hatırlatmaları (portal özeti ve günlük e-posta için ortak sorgular)."""
from __future__ import annotations

from datetime import date

BITIS_SQL = """
SELECT s.id, s.karsi_taraf, s.hizmet_turu, s.bitis, s.otomatik_yenileme, s.hatirlatma_gun,
       (s.bitis - current_date) AS kalan_gun
FROM sozlesme s
WHERE s.durum = 'aktif' AND s.bitis IS NOT NULL
  AND s.bitis >= current_date AND s.bitis - current_date <= s.hatirlatma_gun
ORDER BY s.bitis"""

BITMIS_SQL = """
SELECT s.id, s.karsi_taraf, s.hizmet_turu, s.bitis, (current_date - s.bitis) AS gecen_gun
FROM sozlesme s
WHERE s.durum = 'aktif' AND s.bitis IS NOT NULL AND s.bitis < current_date AND NOT s.otomatik_yenileme
ORDER BY s.bitis"""

ODEME_SQL = """
SELECT o.id, o.vade, o.tutar, o.tahmini, s.id AS sozlesme_id, s.karsi_taraf, coalesce(o.para_birimi, s.para_birimi) AS para_birimi, s.odeme_yonu, o.aciklama,
       (o.vade - current_date) AS kalan_gun
FROM sozlesme_odeme o JOIN sozlesme s ON s.id = o.sozlesme_id
WHERE NOT o.odendi AND s.durum = 'aktif' AND o.vade <= current_date + %s::int
ORDER BY o.vade"""


def ozet(con, odeme_gun: int = 7) -> dict:
    """con: dict_row döndüren psycopg bağlantısı."""
    bitis = con.execute(BITIS_SQL).fetchall()
    bitmis = con.execute(BITMIS_SQL).fetchall()
    odemeler = con.execute(ODEME_SQL, (odeme_gun,)).fetchall()
    # Endeksli (TÜFE/ÜFE), dövize endeksli ve elle oranlı artışlarda tarihi gelmiş ya da 30 gün içinde gelecek, gerçekleşen oranı girilmemiş olanlar
    from . import sozlesme_hesap as sh
    artis = []
    for k in con.execute("""SELECT k.*, s.karsi_taraf FROM sozlesme_kalem k JOIN sozlesme s ON s.id=k.sozlesme_id
                            WHERE s.durum='aktif' AND k.artis_turu IN ('tufe','ufe','tufe_ufe','elle','doviz_usd','doviz_eur')""").fetchall():
        gercek = {r["tarih"]: r for r in con.execute("SELECT * FROM sozlesme_artis WHERE kalem_id=%s", (k["id"],)).fetchall()}
        son = k["son_vade"] or date.max
        for t in sh.bekleyen_endeks(k, gercek):
            if t <= son:
                artis.append({"sozlesme_id": k["sozlesme_id"], "karsi_taraf": k["karsi_taraf"], "kalem": k["ad"], "tarih": t,
                              "endeks": sh.ARTIS_TURU[k["artis_turu"]]})
    return {
        "artis_bekleyen": sorted(artis, key=lambda x: x["tarih"]),
        "yaklasan_bitis": bitis,
        "suresi_dolan": bitmis,
        "geciken_odeme": [o for o in odemeler if o["kalan_gun"] < 0],
        "yaklasan_odeme": [o for o in odemeler if o["kalan_gun"] >= 0],
    }


def eposta_metni(o: dict, portal_url: str = "") -> str | None:
    def tl(v, pb):
        return "" if v is None else f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + f" {pb}"

    def t(d):
        return d.strftime("%d.%m.%Y") if isinstance(d, date) else ""

    satir = []
    if o["geciken_odeme"]:
        satir.append("VADESİ GEÇMİŞ ÖDEMELER")
        satir += [f"  - {x['karsi_taraf']}: {t(x['vade'])} ({-x['kalan_gun']} gün geçti) {tl(x['tutar'], x['para_birimi'])}" for x in o["geciken_odeme"]]
    if o["yaklasan_odeme"]:
        satir.append("\nYAKLAŞAN ÖDEMELER (7 gün)")
        satir += [f"  - {x['karsi_taraf']}: {t(x['vade'])} ({x['kalan_gun']} gün kaldı) {tl(x['tutar'], x['para_birimi'])}" for x in o["yaklasan_odeme"]]
    if o["yaklasan_bitis"]:
        satir.append("\nBİTİŞİ YAKLAŞAN SÖZLEŞMELER")
        satir += [f"  - {x['karsi_taraf']} ({x['hizmet_turu'] or '-'}): {t(x['bitis'])} ({x['kalan_gun']} gün kaldı)"
                  + (" · otomatik yenilenir" if x["otomatik_yenileme"] else "") for x in o["yaklasan_bitis"]]
    if o["suresi_dolan"]:
        satir.append("\nSÜRESİ DOLMUŞ, KAPATILMAMIŞ SÖZLEŞMELER")
        satir += [f"  - {x['karsi_taraf']}: {t(x['bitis'])} tarihinde bitti" for x in o["suresi_dolan"]]
    if o.get("artis_bekleyen"):
        satir.append("\nORANI GİRİLMESİ GEREKEN ENDEKS ARTIŞLARI")
        satir += [f"  - {x['karsi_taraf']} / {x['kalem']}: {t(x['tarih'])} ({x['endeks']})" for x in o["artis_bekleyen"]]
    if not satir:
        return None
    if portal_url:
        satir.append(f"\nAyrıntılar: {portal_url}/sozlesmeler")
    return "\n".join(satir)
