"""Giriş güvenliği: resimli doğrulama kodu ("Ben robot değilim") ve hatalı denemelerde geçici kilit."""
from __future__ import annotations

import random
import secrets
import time
from collections import defaultdict, deque

KARAKTER = "ACDEFHJKMNPRTUVWXY34679"   # karışabilecek harf/rakamlar yok (0/O, 1/I, 5/S, 8/B, 2/Z)
KOD_UZUNLUK = 5
KOD_OMRU = 300                         # sn
DENEME_SINIRI = 5                      # bu kadar hatalı denemeden sonra
KILIT_SURESI = 600                     # sn kilit

_hatalar: dict[str, deque] = defaultdict(deque)


def yeni_kod(session) -> str:
    kod = "".join(secrets.choice(KARAKTER) for _ in range(KOD_UZUNLUK))
    session["dogrulama"] = {"kod": kod, "t": time.time()}
    return kod


def kod_dogru(session, girilen: str) -> bool:
    d = session.pop("dogrulama", None)       # her kod tek kullanımlık
    if not d or time.time() - d.get("t", 0) > KOD_OMRU:
        return False
    return secrets.compare_digest((girilen or "").strip().upper(), d["kod"])


def kod_png(kod: str) -> bytes:
    """Bozulmuş harfler ve gürültüyle PNG doğrulama resmi (metin olarak okunamaz)."""
    import io
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    r = random.SystemRandom()
    w, h = 200, 64
    img = Image.new("RGB", (w, h), (238, 243, 239))
    d = ImageDraw.Draw(img)
    for _ in range(6):
        d.line([(r.randint(0, w), r.randint(0, h)) for _ in range(3)], fill=r.choice([(122, 163, 146), (95, 133, 118), (159, 184, 173)]), width=2)
    for i, c in enumerate(kod):
        font = ImageFont.load_default(size=r.randint(30, 38))
        harf = Image.new("RGBA", (48, 56), (0, 0, 0, 0))
        renk = r.choice([(31, 78, 70), (44, 110, 63), (33, 64, 52)])
        ImageDraw.Draw(harf).text((8, 4), c, font=font, fill=renk, stroke_width=1, stroke_fill=renk)
        harf = harf.rotate(r.randint(-28, 28), resample=Image.BICUBIC, expand=False)
        img.paste(harf, (10 + i * 36 + r.randint(-4, 4), r.randint(0, 10)), harf)
    for _ in range(260):
        d.point((r.randint(0, w - 1), r.randint(0, h - 1)), fill=(95, 133, 118))
    d.arc([r.randint(-40, 20), r.randint(-10, 20), r.randint(150, 240), r.randint(40, 90)], 0, 180, fill=(31, 78, 70), width=2)
    img = img.filter(ImageFilter.SMOOTH)
    bio = io.BytesIO(); img.save(bio, "PNG")
    return bio.getvalue()


def _temizle(anahtar: str):
    q = _hatalar[anahtar]
    while q and time.time() - q[0] > KILIT_SURESI:
        q.popleft()


def kilitli(*anahtarlar: str) -> int:
    """Kilitliyse kalan saniye, değilse 0."""
    kalan = 0
    for a in anahtarlar:
        _temizle(a)
        q = _hatalar[a]
        if len(q) >= DENEME_SINIRI:
            kalan = max(kalan, int(KILIT_SURESI - (time.time() - q[-DENEME_SINIRI])))
    return max(kalan, 0)


def hata_kaydet(*anahtarlar: str):
    for a in anahtarlar:
        _hatalar[a].append(time.time())


def basarili(*anahtarlar: str):
    for a in anahtarlar:
        _hatalar.pop(a, None)
