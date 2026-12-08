"""E-posta gönderimi (SMTP). Ayarlar ortam değişkenlerinden okunur; tanımlı değilse sessizce atlanır.

SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASS, SMTP_FROM, SMTP_TLS (starttls|ssl|yok), PORTAL_URL
"""
from __future__ import annotations

import logging
import os
import smtplib
import ssl
import threading
from email.message import EmailMessage

log = logging.getLogger("eposta")


def ayarli() -> bool:
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_FROM"))


def portal_url(yol: str = "") -> str:
    return os.environ.get("PORTAL_URL", "").rstrip("/") + yol


def gonder(alicilar, konu: str, metin: str) -> bool:
    alicilar = sorted({a.strip() for a in (alicilar or []) if a and "@" in a})
    if not alicilar or not ayarli():
        if alicilar:
            log.info("SMTP tanımlı değil, e-posta gönderilmedi: %s → %s", konu, alicilar)
        return False
    m = EmailMessage()
    m["From"] = os.environ["SMTP_FROM"]
    m["To"] = ", ".join(alicilar)
    m["Subject"] = konu
    m.set_content(metin + "\n\n—\nArsin OSB Portalı (otomatik bildirim)")
    host, port = os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587"))
    tls = os.environ.get("SMTP_TLS", "starttls").lower()
    try:
        if tls == "ssl":
            s = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=20)
        else:
            s = smtplib.SMTP(host, port, timeout=20)
            if tls == "starttls":
                s.starttls(context=ssl.create_default_context())
        with s:
            if os.environ.get("SMTP_USER"):
                s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
            s.send_message(m)
        return True
    except Exception as e:  # bildirim hatası işlemi durdurmaz
        log.warning("E-posta gönderilemedi (%s): %s", konu, e)
        return False


def arka_planda(alicilar, konu: str, metin: str) -> None:
    """İstek yanıtını bekletmeden gönderir."""
    threading.Thread(target=gonder, args=(alicilar, konu, metin), daemon=True).start()
