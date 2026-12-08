"""Free/low-cost WhatsApp alerts. Three providers, auto-detected:

1. Meta WhatsApp Cloud API (official; free test setup)
   Env: WHATSAPP_TOKEN + WHATSAPP_PHONE_NUMBER_ID (+ WHATSAPP_API_VERSION,
   default v22.0 — use the version shown in your Meta app dashboard).
   Test recipients can be messaged directly; production numbers need an
   approved template for business-initiated messages outside the 24h window.
2. TextMeBot (same maker as CallMeBot; 2-day free demo, then $1/mo for
   sending to yourself) — Env: TEXTMEBOT_APIKEY
   Setup: request a key at textmebot.com (sent by email), add your number
   and link your WhatsApp via the emailed links.
3. CallMeBot free API (personal use; bot slots are often full — check
   callmebot.com for the current number) — Env: CALLMEBOT_APIKEY
   Setup: WhatsApp the bot number "I allow callmebot to send me messages"
   and it replies with your key.

Common env:
  WHATSAPP_PHONE     recipient number, international format e.g. +8801XXXXXXXXX
  WHATSAPP_PROVIDER  optional force: meta | textmebot | callmebot
  WHATSAPP_ENABLED   0/false/no disables even when configured

Priority when several are configured: meta > textmebot > callmebot
(override with WHATSAPP_PROVIDER). With no provider configured this module
is unused and Telegram-only behaviour is unchanged. Third-party gateways
are best-effort — monitor.py treats their failures as warnings when
Telegram is also configured.
"""
import json
import re
import time

import requests

sleep = time.sleep  # patchable seam for tests: whatsapp_sender.sleep(...)

CALLMEBOT_URL = "https://api.callmebot.com/whatsapp.php"
TEXTMEBOT_URL = "https://api.textmebot.com/send.php"
META_GRAPH_BASE = "https://graph.facebook.com"
MESSAGE_LIMIT = 3900  # WhatsApp allows 4096 chars; keep the same margin as Telegram chunking
TEMPLATE_PARAM_LIMIT = 900  # keep each template body variable comfortably short
PROVIDERS = ("meta", "textmebot", "callmebot")


def normalize_phone(value):
    """Digits only, international format: '+880 1XXX-XXXXXX' -> '8801XXXXXXXXX'."""
    digits = re.sub(r"[^\d]", "", str(value or ""))
    if digits.startswith("00"):
        digits = digits[2:]
    return digits


def resolve_provider(apikey=None, textmebot_apikey=None, meta_token=None,
                     phone_number_id=None, provider=None):
    configured = {
        "meta": bool(str(meta_token or "").strip() and str(phone_number_id or "").strip()),
        "textmebot": bool(str(textmebot_apikey or "").strip()),
        "callmebot": bool(str(apikey or "").strip()),
    }
    if provider:
        provider = str(provider).strip().lower()
        return provider if configured.get(provider) else None
    for name in PROVIDERS:
        if configured[name]:
            return name
    return None


def is_configured(phone, apikey=None, textmebot_apikey=None, meta_token=None,
                  phone_number_id=None, enabled=True, provider=None):
    return bool(enabled) and bool(normalize_phone(phone)) and bool(
        resolve_provider(apikey, textmebot_apikey, meta_token, phone_number_id, provider))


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


def _gateway_error(provider, response):
    body = getattr(response, "text", "") or ""
    lowered = body.lower()
    if response.status_code != 200 or "key is wrong" in lowered or "invalid api key" in lowered:
        detail = re.sub(r"\s+", " ", body).strip()[:200]
        raise RuntimeError(f"{provider} HTTP {response.status_code}: {detail}")
    # Some gateways return HTTP 200 with an error in the body (e.g. TextMeBot
    # "ERROR: ... not allowed / invalid recipient"). Treat those as failures
    # so the bot never reports "sent" when delivery was refused.
    if "error" in lowered[:400]:
        detail = re.sub(r"\s+", " ", body).strip()[:200]
        raise RuntimeError(f"{provider} refused message: {detail}")


def _rate_limited(provider, response):
    """True when the gateway is throttling us (e.g. TextMeBot's 1 msg/5s)."""
    body = getattr(response, "text", "") or ""
    lowered = body.lower()
    return response.status_code == 429 or "limit of" in lowered or "add a delay" in lowered


def _send_with_retry(label, sender, session, timeout):
    """Send one chunk; on throttling wait 6s and retry up to 3 times."""
    for attempt in range(4):
        response = sender()
        if not _rate_limited(label, response):
            _gateway_error(label, response)
            return response
        sleep(6)
    _gateway_error(label, response)
    return response


def _send_callmebot(session, phone, apikey, chunks, timeout):
    for chunk in chunks:
        _send_with_retry("CallMeBot", lambda: session.get(
            CALLMEBOT_URL,
            params={"phone": phone, "text": chunk, "apikey": str(apikey).strip()},
            timeout=timeout), session, timeout)


def _send_textmebot(session, phone, apikey, chunks, timeout):
    for chunk in chunks:
        response = _send_with_retry("TextMeBot", lambda: session.get(
            TEXTMEBOT_URL,
            params={"recipient": phone, "apikey": str(apikey).strip(), "text": chunk},
            timeout=timeout), session, timeout)
        # Log the gateway's reply with the key redacted, so a real run shows
        # whether it was queued, refused, or pending number verification.
        body = re.sub(r"[A-Za-z0-9]{8,}", "***", getattr(response, "text", "") or "")
        print(f"TextMeBot reply: {re.sub(chr(10), ' ', body).strip()[:180]}")
        return response


def _send_meta(session, phone, token, phone_number_id, api_version, chunks, timeout,
               template_name=None, template_lang="en_US"):
    url = f"{META_GRAPH_BASE}/{api_version}/{phone_number_id}/messages"
    headers = {"Authorization": f"Bearer {str(token).strip()}",
               "Content-Type": "application/json"}

    def send_payload(payload):
        response = session.post(url, json=payload, headers=headers, timeout=timeout)
        body = getattr(response, "text", "") or ""
        ok = response.status_code == 200
        if ok:
            try:
                data = response.json()
            except Exception:
                try:
                    data = json.loads(body)
                except Exception:
                    data = {}
            ok = bool((data or {}).get("messages"))
        # Present a synthetic status so _send_with_retry also sees Meta
        # failures (incl. throttling) in the response text.
        response.status_code = 200 if ok else (429 if _rate_limited("Meta", response) else 400)
        return response

    for chunk in chunks:
        if template_name:
            # Template messages can be delivered at any time (no 24h window
            # needed). The template body is a single {{1}} variable holding
            # the alert text. On the free Meta test number this sends to a
            # verified test recipient; no payment method is required.
            payload = {
                "messaging_product": "whatsapp",
                "to": phone,
                "type": "template",
                "template": {
                    "name": template_name,
                    "language": {"code": template_lang},
                    "components": [{
                        "type": "body",
                        "parameters": [{"type": "text", "text": chunk}],
                    }],
                },
            }
        else:
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": phone,
                "type": "text",
                "text": {"body": chunk},
            }
        _send_with_retry("Meta WhatsApp", lambda: send_payload(payload), session, timeout)
        # Meta also enforces a messaging rate limit (80 msg/s at the low
        # tier); a short pause keeps us well below it.
        time.sleep(0.3)


def send_whatsapp(text, phone, apikey=None, textmebot_apikey=None, meta_token=None,
                  phone_number_id=None, api_version="v22.0", provider=None,
                  template_name=None, template_lang="en_US",
                  session=None, timeout=20):
    """Send one message (chunked if needed) via the configured provider.

    With template_name set, the Meta provider sends template messages
    (deliverable any time, e.g. on the free test number)."""
    phone = normalize_phone(phone)
    chosen = resolve_provider(apikey, textmebot_apikey, meta_token, phone_number_id, provider)
    if not phone or not chosen:
        raise ValueError(
            "No WhatsApp provider configured: set WHATSAPP_TOKEN + "
            "WHATSAPP_PHONE_NUMBER_ID (meta), TEXTMEBOT_APIKEY, or CALLMEBOT_APIKEY")
    if chosen == "meta" and template_name:
        chunks = chunk_message(text, limit=TEMPLATE_PARAM_LIMIT)
    else:
        chunks = chunk_message(text)
    own_session = session is None
    session = session or requests.Session()
    try:
        if chosen == "meta":
            _send_meta(session, phone, meta_token, phone_number_id, api_version, chunks,
                       timeout, template_name=template_name, template_lang=template_lang)
        elif chosen == "textmebot":
            _send_textmebot(session, phone, textmebot_apikey, chunks, timeout)
        else:
            _send_callmebot(session, phone, apikey, chunks, timeout)
    finally:
        if own_session:
            session.close()
