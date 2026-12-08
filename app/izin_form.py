"""FR.27 / FR.28 izin formlarının düzenlenebilir şablonları.

Şablon düz HTML'dir; doldurulacak yerler <span class="alan" data-alan="ad_soyad">Ad Soyad</span> biçimindeki alanlardır.
Yetkili ekranda metni/düzeni değiştirip kaydeder; yeni formlar en son kaydedilen sürümle üretilir.
"""
from __future__ import annotations

import html
import re

ALANLAR = {
    "tarih": "Talep tarihi", "tc_no": "TC kimlik no", "ad_soyad": "Ad soyad", "gorev": "Görev", "birim": "Birim",
    "izin_yillari": "İzin yılları", "baslangic": "Başlangıç", "bitis": "Bitiş", "gun": "Gün sayısı", "donus": "İşe dönüş",
    "izin_adresi": "İzin adresi", "izin_telefonu": "İzin telefonu", "neden": "Mazeret nedeni", "cikis_saati": "Çıkış saati",
    "donus_saati": "Dönüş saati", "onaylayan_unvan": "Onaylayan unvanı (Birim Sorumlusu / YK Başkanı)",
    "onaylayan_adi": "Onaylayan adı", "onay_kutulari": "☐ Uygundur ☐ Uygun Değildir (birim / YK)",
    "mudur_unvan": "Müdür unvanı", "mudur_adi": "Müdür adı", "mudur_kutulari": "☐ Uygundur ☐ Uygun Değildir (müdür)",
    "yil_tablosu": "Yıl / izin süresi / kullanılacak / kalan tablosu", "hazirlayan": "Formu dolduran", "evrak_sayi": "Evrak sayısı",
}
HTML_ALANLAR = {"onay_kutulari", "mudur_kutulari", "yil_tablosu"}


def a(alan: str) -> str:
    return f'<span class="alan" data-alan="{alan}" contenteditable="false">{ALANLAR[alan]}</span>'


def _ust(baslik: str, kod: str, rev_tarih: str, rev_no: str) -> str:
    return f"""<table class="ust"><tbody>
<tr><td class="logo" rowspan="5">ARSİN OSB</td><td class="ad" rowspan="5">{baslik}</td><td>Doküman Kodu</td><td>{kod}</td></tr>
<tr><td>Yayın Tarihi</td><td>19.11.2015</td></tr>
<tr><td>Revizyon Tarihi</td><td>{rev_tarih}</td></tr>
<tr><td>Revizyon No</td><td>{rev_no}</td></tr>
<tr><td>Sayfa No</td><td>1/1</td></tr></tbody></table>
<p class="sag">Tarih: {a('tarih')}</p>
<p class="orta b" style="margin-top:6mm">TRABZON ARSİN ORGANİZE SANAYİ BÖLGESİ<br>YÖNETİM KURULU BAŞKANLIĞI’NA</p>"""


VARSAYILAN = {
    "fr27": _ust("YILLIK İZİN TALEP FORMU", "FR.27", "", "00") + f"""
<p style="text-indent:12mm;margin-top:6mm">{a('tc_no')} TC nolu, Trabzon-Arsin Organize Sanayi Bölge Müdürlüğünde çalışan personelinizim.
{a('izin_yillari')} yılına/yıllarına ait yıllık ücretli iznimi {a('baslangic')} ve {a('bitis')} tarihleri arasında, {a('gun')} gün olarak kullanmak istiyorum.</p>
<p style="text-indent:12mm">Gereğinin yapılmasını arz ederim.</p>
<div class="imza"><div></div><div><b>{a('ad_soyad')}</b><br>Adı Soyadı / İmza<div class="cizgi"></div></div></div>
<p><b>İzin Kullanacağım Adres:</b> {a('izin_adresi')}</p>
<p><b>Telefon:</b> {a('izin_telefonu')}</p>
<div class="bolum">
<p><b>{a('onaylayan_unvan')}</b> {a('onay_kutulari')}</p>
<div class="imza"><div></div><div><b>{a('onaylayan_adi')}</b><br>Adı-Soyadı / İmza<div class="cizgi"></div></div></div>
</div>
<div class="bolum">
<p><b>Sekreterlik Tarafından Doldurulacaktır.</b></p>
<p>Personelin aşağıda tanımlanan sürelerde yıllık izin hakkı bulunmaktadır. Bilgi edinmenizi rica ederim.</p>
<div>{a('yil_tablosu')}</div>
<div class="imza"><div></div><div><b>{a('hazirlayan')}</b><br>Formu Dolduran<br>Adı – Soyadı / İmza<div class="cizgi"></div></div></div>
</div>""",
    "fr28": _ust("MAZERET İZİN FORMU", "FR.28", "21.01.2016", "01") + f"""
<p style="text-indent:12mm;margin-top:6mm">{a('baslangic')} ve {a('bitis')} tarihleri arasında ({a('gun')} gün) mazeret izni kullanmak istiyorum.</p>
<p style="text-indent:12mm">Gereğinin yapılmasını arz ederim.</p>
<div class="imza"><div></div><div><b>{a('ad_soyad')}</b><br>Adı Soyadı / İmza<div class="cizgi"></div></div></div>
<p><b>Mazeret Nedeni:</b> {a('neden')}</p>
<p><b>Çıkış Saati:</b> {a('cikis_saati')}</p>
<p><b>Dönüş Saati:</b> {a('donus_saati')}</p>
<div class="bolum">
<p><b>Birim Sorumlusu Onayı</b></p>
<div class="imza"><div></div><div><b>{a('onaylayan_adi')}</b><br>Adı-Soyadı / İmza<div class="cizgi"></div></div></div>
</div>
<div class="bolum">
<p><b>{a('mudur_unvan')}</b> {a('mudur_kutulari')}</p>
<div class="imza"><div></div><div><b>{a('mudur_adi')}</b><br>Adı-Soyadı / İmza<div class="cizgi"></div></div></div>
</div>""",
}

_ALAN_RE = re.compile(r'<span\b[^>]*\bdata-alan="(\w+)"[^>]*>.*?</span>', re.S)


def temizle(h: str) -> str:
    """Yetkili kullanıcının kaydettiği şablondan çalıştırılabilir içeriği ayıklar."""
    h = re.sub(r"<\s*(script|style|iframe|object|embed|form|button|textarea|select)\b.*?<\s*/\s*\1\s*>", "", h, flags=re.S | re.I)
    h = re.sub(r"<\s*/?\s*(script|style|iframe|object|embed|link|meta|form|input|button|textarea|select|base)\b[^>]*>", "", h, flags=re.I)
    h = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", h, flags=re.I)
    h = re.sub(r"(href|src)\s*=\s*(\"|')\s*javascript:[^\"']*\2", "", h, flags=re.I)
    return h.strip()


def kutular(uygun: bool, uygun_degil: bool) -> str:
    k = lambda x: f'<span class="kutu{" x" if x else ""}"></span>'  # noqa: E731
    return f"{k(uygun)} Uygundur {k(uygun_degil)} Uygun Değildir"


def yil_tablosu(dagilim: list[dict], asan: float, sayi) -> str:
    satir = "".join(f"<tr><td>{r['yil']}</td><td>{sayi(r['sure'])}</td><td>{sayi(r['kullanilacak']) if r['kullanilacak'] else '–'}</td>"
                    f"<td>{sayi(r['kalan'])}</td></tr>" for r in dagilim)
    if asan > 0:
        satir += f"<tr><td>Hak ediş öncesi</td><td>–</td><td>{sayi(asan)}</td><td>-{sayi(asan)}</td></tr>"
    top_sure = sum(r["sure"] for r in dagilim)
    top_kul = sum(r["kullanilacak"] for r in dagilim) + asan
    top_kalan = sum(r["kalan"] for r in dagilim) - asan
    return ('<table class="liste"><thead><tr><th>Yılı</th><th>İzin Süresi (Gün)</th><th>Kullanılacak İzin (Gün)</th><th>Kalan İzin</th></tr></thead>'
            f"<tbody>{satir}<tr class=\"b\"><td>Toplam</td><td>{sayi(top_sure)}</td><td>{sayi(top_kul)}</td><td>{sayi(top_kalan)}</td></tr></tbody></table>")


def doldur(sablon: str, degerler: dict) -> str:
    def degistir(m):
        alan = m.group(1)
        v = degerler.get(alan)
        if alan in HTML_ALANLAR:
            return v or ""
        if v in (None, ""):
            return '<span class="bos">..............................</span>'
        return f'<span class="dolu">{html.escape(str(v))}</span>'
    return _ALAN_RE.sub(degistir, sablon)
