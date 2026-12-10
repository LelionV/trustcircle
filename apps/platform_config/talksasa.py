"""
TalkSasa bulk SMS over its REST API.

The base URL, sender ID and API key are set in Payments, SMS & email > SMS.
Requests use the v3 API: POST <base_url>/sms/send with a bearer token and the
fields recipient, sender_id, type ("plain") and message. TalkSasa can answer
HTTP 200 with {"status": "error", "message": ...}, so the body is checked too.
"Check connection" calls GET <base_url>/balance, which only needs a valid key.
The test button in the admin screen sends one real message so you can confirm
delivery before switching SMS on.
"""
import json
import logging
import urllib.error
import urllib.request

log = logging.getLogger("apps.sms")


class SmsError(RuntimeError):
    pass


def _request(cfg, method, path, payload=None):
    req = urllib.request.Request(
        cfg.base_url.rstrip("/") + "/" + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
        headers={"Authorization": f"Bearer {cfg.key()}", "Accept": "application/json",
                 "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as res:  # noqa: S310 - base URL is set by an administrator
            raw = res.read() or b"{}"
    except urllib.error.HTTPError as exc:  # must come before OSError: HTTPError is a subclass of it
        detail = exc.read().decode(errors="replace")[:200]
        if exc.code in (401, 403):
            raise SmsError("TalkSasa refused the API key. Copy it again from your TalkSasa account.") from exc
        raise SmsError(f"TalkSasa answered {exc.code}: {_message(detail) or detail}") from exc
    except OSError as exc:
        raise SmsError(f"Couldn't reach TalkSasa: {exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise SmsError("TalkSasa sent a reply that isn't JSON. Check the API address.") from exc
    if isinstance(data, dict) and str(data.get("status", "")).lower() == "error":
        raise SmsError(f"TalkSasa refused the request: {data.get('message') or 'no reason given'}")
    return data


def _message(text):
    try:
        data = json.loads(text)
    except ValueError:
        return ""
    return data.get("message", "") if isinstance(data, dict) else ""


def send_one(cfg, phone: str, message: str) -> dict:
    return _request(cfg, "POST", "sms/send", {
        "recipient": phone.lstrip("+"),
        "sender_id": cfg.sender_id,
        "type": "plain",
        "message": message,
    })


def check_account(cfg) -> dict:
    """Confirm the API key works and report the account balance when TalkSasa gives one."""
    data = _request(cfg, "GET", "balance")
    info = data.get("data") if isinstance(data, dict) else None
    balance = None
    if isinstance(info, dict):
        balance = info.get("remaining_balance") or info.get("balance") or info.get("remaining_units")
    elif isinstance(info, (str, int, float)):
        balance = info
    return {"ok": True, "balance": balance}


def send_bulk(cfg, phones, message: str) -> dict:
    """Send one message to many numbers. Failures are reported per number, not raised."""
    sent, failed = 0, []
    for phone in phones:
        try:
            send_one(cfg, phone, message)
            sent += 1
        except SmsError as exc:
            log.warning("TalkSasa send to %s failed: %s", phone, exc)
            failed.append({"phone": phone, "error": str(exc)})
    return {"sent": sent, "failed": failed}
