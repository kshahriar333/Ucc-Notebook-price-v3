"""Free WhatsApp alerts via CallMeBot (personal use only).

Setup (one-time, on the phone that should receive alerts):
  1. Open https://www.callmebot.com/blog/free-api-whatsapp-messages/ and note
     the *current* bot number (it changes; the site shows the live one).
  2. Save it as a contact and WhatsApp it: I allow callmebot to send me messages
  3. The bot replies with your API key.

Configure the monitor with environment variables:
  WHATSAPP_PHONE    your number in international format, e.g. +8801XXXXXXXXX
  CALLMEBOT_APIKEY  the key from step 3  (keep it in GitHub Secrets)
  WHATSAPP_ENABLED  set to 0/false/no to disable even when configured

Without these, this module is simply not used and Telegram-only behaviour
is unchanged. CallMeBot is a third-party free gateway: messages go only to
your own number, delivery can be queued/delayed, and reliability is best
effort — which is why monitor.py treats WhatsApp failures as warnings when
Telegram is also configured.
"""
import re

import requests

API_URL = "https://api.callmebot.com/whatsapp.php"
MESSAGE_LIMIT = 3900  # WhatsApp allows 4096 chars; keep the same margin as Telegram chunking


def normalize_phone(value):
    """Digits only, international format: '+880 1XXX-XXXXXX' -> '8801XXXXXXXXX'."""
    digits = re.sub(r"[^\d]", "", str(value or ""))
    if digits.startswith("00"):
        digits = digits[2:]
    return digits


def is_configured(phone, apikey, enabled=True):
    return bool(enabled) and bool(normalize_phone(phone)) and bool(str(apikey or "").strip())


def chunk_message(text, limit=MESSAGE_LIMIT):
    """Split on line boundaries when possible (same policy as Telegram)."""
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            chunks.append(text[:limit])
            text = text[limit:]
        else:
            chunks.append(text[:cut])
            text = text[cut + 1:]
    if text:
        chunks.append(text)
    return chunks


def send_whatsapp(text, phone, apikey, session=None, timeout=20):
    """Send one message (chunked if needed) via the CallMeBot free API."""
    phone = normalize_phone(phone)
    if not phone or not str(apikey or "").strip():
        raise ValueError("WHATSAPP_PHONE and CALLMEBOT_APIKEY must both be set")
    own_session = session is None
    session = session or requests.Session()
    try:
        for chunk in chunk_message(text):
            response = session.get(
                API_URL,
                params={"phone": phone, "text": chunk, "apikey": str(apikey).strip()},
                timeout=timeout,
            )
            body = getattr(response, "text", "") or ""
            lowered = body.lower()
            if response.status_code != 200 or "key is wrong" in lowered or "invalid api key" in lowered:
                detail = re.sub(r"\s+", " ", body).strip()[:200]
                raise RuntimeError(f"CallMeBot HTTP {response.status_code}: {detail}")
    finally:
        if own_session:
            session.close()
