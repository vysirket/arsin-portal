"""FR.27 / FR.28 izin formlarının düzenlenebilir şablonları.

Şablon düz HTML'dir; doldurulacak yerler <span class="alan" data-alan="ad_soyad">Ad Soyad</span> biçimindeki alanlardır.
Yetkili ekranda metni/düzeni değiştirip kaydeder; yeni formlar en son kaydedilen sürümle üretilir.
"""
from __future__ import annotations

import html
import re

SABLON_SURUM = 3          # şablon yapısı değişince artırılır; eski kayıtlı sürümler kullanılmaz
FORM_ADLARI = {"fr27": "FR.27 Yıllık izin talep formu", "fr28": "FR.28 Mazeret izin formu", "dilekce": "İzin dilekçesi"}

ALANLAR = {
    "tarih": "Talep tarihi", "tc_no": "TC kimlik no", "ad_soyad": "Ad soyad", "gorev": "Görev", "birim": "Birim",
    "izin_turu": "İzin türü", "izin_yillari": "İzin yılları", "baslangic": "Başlangıç", "bitis": "Bitiş", "gun": "Gün sayısı",
    "donus": "İşe dönüş", "izin_adresi": "İzin adresi", "izin_telefonu": "İzin telefonu", "neden": "Mazeret nedeni",
    "cikis_saati": "Çıkış saati", "donus_saati": "Dönüş saati", "hitap": "Hitap (BÖLGE MÜDÜRLÜĞÜNE / YK BAŞKANLIĞINA)",
    "izin_bilgisi": "İzin bilgisi tablosu (hak / kullanılacak / kalan)",
    "amir_imza": "Birim amiri onay ve imza bloğu", "mudur_imza": "Bölge Müdürü (müdür izninde YK) onay ve imza bloğu",
    "form_adi": "Ekli form adı", "evrak_sayi": "Evrak sayısı",
}
HTML_ALANLAR = {"izin_bilgisi", "amir_imza", "mudur_imza", "hitap"}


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
<p class="orta b" style="margin-top:6mm">TRABZON ARSİN ORGANİZE SANAYİ BÖLGESİ<br>{a('hitap')}</p>"""


_IMZA = f"""<div class="imza"><div></div><div><b>{a('ad_soyad')}</b><br>{a('gorev')}<br>İmza<div class="cizgi"></div></div></div>"""

VARSAYILAN = {
    "fr27": _ust("YILLIK İZİN TALEP FORMU", "FR.27", "", "00") + f"""
<p style="text-indent:12mm;margin-top:6mm">{a('tc_no')} TC nolu, Trabzon-Arsin Organize Sanayi Bölge Müdürlüğünde {a('gorev')} olarak çalışan personelinizim.
{a('izin_yillari')} yılına/yıllarına ait yıllık ücretli iznimi {a('baslangic')} ve {a('bitis')} tarihleri arasında, {a('gun')} gün olarak kullanmak istiyorum.</p>
<p style="text-indent:12mm">Gereğinin yapılmasını arz ederim.</p>
<p><b>İzin Kullanacağım Adres:</b> {a('izin_adresi')}</p>
<p><b>İrtibat Telefonu:</b> {a('izin_telefonu')}</p>
<p style="margin-top:4mm"><b>İzin Bilgisi</b> (işe dönüş: {a('donus')})</p>
<div>{a('izin_bilgisi')}</div>
{_IMZA}
<div class="onaylar">{a('amir_imza')}{a('mudur_imza')}</div>""",
    "fr28": _ust("MAZERET İZİN FORMU", "FR.28", "21.01.2016", "01") + f"""
<p style="text-indent:12mm;margin-top:6mm">{a('baslangic')} ve {a('bitis')} tarihleri arasında ({a('gun')} gün) mazeret izni kullanmak istiyorum.</p>
<p style="text-indent:12mm">Gereğinin yapılmasını arz ederim.</p>
<p><b>Mazeret Nedeni:</b> {a('neden')}</p>
<p><b>Çıkış Saati:</b> {a('cikis_saati')} &nbsp;&nbsp; <b>Dönüş Saati:</b> {a('donus_saati')}</p>
<p><b>İrtibat Telefonu:</b> {a('izin_telefonu')}</p>
{_IMZA}
<div class="onaylar">{a('amir_imza')}{a('mudur_imza')}</div>""",
    "dilekce": f"""<p class="orta b" style="margin-top:10mm">TRABZON ARSİN ORGANİZE SANAYİ BÖLGESİ<br>{a('hitap')}</p>
<p class="sag" style="margin-top:8mm">{a('tarih')}</p>
<p style="text-indent:12mm;margin-top:8mm">Bölge Müdürlüğünüzde {a('gorev')} olarak görev yapmaktayım. {a('baslangic')} – {a('bitis')} tarihleri arasında {a('gun')} iş günü
{a('izin_turu')} kullanmak istiyorum. İşe dönüş tarihim {a('donus')} olacaktır.</p>
<p style="text-indent:12mm">İzinli olduğum süre içinde {a('izin_adresi')} adresinde bulunacağım; irtibat telefonum {a('izin_telefonu')}.</p>
<p style="text-indent:12mm">Gereğini bilgilerinize arz ederim.</p>
{_IMZA}
<p style="margin-top:14mm">Ek: {a('form_adi')}</p>""",
}


def imza_blogu(baslik: str, ad: str, gorev: str, uygun: bool, uygun_degil: bool, son: bool = False) -> str:
    """Onay / imza bloğu. son=True: en alttaki son onaylayan (Bölge Müdürü / YK), ortalı ve 'ONAY' başlıklı."""
    ad_html = f"<b>{html.escape(ad)}</b>" if ad else '<span class="bos">..............................</span>'
    gorev_html = f"<br>{html.escape(gorev)}" if gorev else ""
    return (f'<div class="onay{" son" if son else ""}"><p class="b baslik">{html.escape(baslik)}</p><p class="kutular">{kutular(uygun, uygun_degil)}</p>'
            f'<p class="orta">{ad_html}{gorev_html}<br>İmza</p><div class="cizgi"></div></div>')


_ALAN_RE = re.compile(r'<span\b[^>]*\bdata-alan="(\w+)"[^>]*>.*?</span>', re.S)


def temizle(h: str) -> str:
    """Yetkili kullanıcının kaydettiği şablondan çalıştırılabilir içeriği ayıklar."""
    h = re.sub(r"<\s*(script|style|iframe|object|embed|form|button|textarea|select)\b.*?<\s*/\s*\1\s*>", "", h, flags=re.S | re.I)
    h = re.sub(r"<\s*/?\s*(script|style|iframe|object|embed|link|meta|form|input|button|textarea|select|base)\b[^>]*>", "", h, flags=re.I)
    h = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", h, flags=re.I)
    h = re.sub(r"(href|src)\s*=\s*(\"|')\s*javascript:[^\"']*\2", "", h, flags=re.I)
    return h.strip()


def kutular(uygun: bool, uygun_degil: bool) -> str:  # noqa: E302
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
