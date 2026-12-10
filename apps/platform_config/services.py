"""
Saving gateway, M-Pesa, SMS and mail settings. Every change is written to the
audit trail, without secret values.
"""
import secrets
from urllib.parse import urlparse

from django.conf import settings
from django.db import transaction

from apps.audit import services as audit
from apps.common.crypto import encrypt
from apps.common.exceptions import BusinessRuleViolation

from .models import MailSettings, MpesaConfig, PaymentGateway, SmsGateway

GATEWAY_NOTES = {
    "INTASEND": "Collects deposits by M-Pesa STK push and card. Copy the secret key from the IntaSend dashboard "
                "and choose a webhook challenge; enter the same challenge in IntaSend's webhook settings.",
    "PESAPAL": "Collects deposits on Pesapal's checkout page (cards and mobile money). Needs the consumer key and "
               "secret, and the public address of this server so Pesapal can call back.",
    "PAYSTACK": "Collects deposits on Paystack's checkout page. Needs the secret key, which Paystack also uses to "
                "sign webhooks, and the public address of this server.",
}


def gateway_rows():
    """All three providers, saved or not, in a stable order."""
    saved = {g.code: g for g in PaymentGateway.objects.all()}
    return [saved.get(code) or PaymentGateway(code=code) for code in PaymentGateway.Code.values]


def gateway_problems(g):
    problems = []
    if not g.secret_key:
        problems.append("the secret key is missing")
    if g.code == PaymentGateway.Code.PESAPAL and not g.public_key:
        problems.append("the consumer key is missing")
    if g.code == PaymentGateway.Code.INTASEND and not g.webhook_secret:
        problems.append("the webhook challenge is missing")
    if g.code in (PaymentGateway.Code.PESAPAL, PaymentGateway.Code.PAYSTACK) and not g.callback_base_url:
        problems.append("the public address of this server is missing")
    return problems


def _gateway_snapshot(g):
    return {"is_enabled": g.is_enabled, "environment": g.environment, "public_key": g.public_key,
            "callback_base_url": g.callback_base_url, "secret_set": bool(g.secret_key),
            "webhook_secret_set": bool(g.webhook_secret)}


@transaction.atomic
def save_gateway(code, data, *, actor, request=None):
    if code not in PaymentGateway.Code.values:
        raise BusinessRuleViolation("Unknown payment provider.", code="unknown_gateway")
    g = PaymentGateway.objects.select_for_update().filter(code=code).first() or PaymentGateway(code=code)
    before = _gateway_snapshot(g)
    for name in ("environment", "public_key", "callback_base_url"):
        if name in data:
            setattr(g, name, data[name])
    # A blank secret means "keep the one already saved".
    if data.get("secret_key"):
        g.secret_key = encrypt(data["secret_key"])
    if data.get("webhook_secret"):
        g.webhook_secret = encrypt(data["webhook_secret"])
    if "is_enabled" in data:
        g.is_enabled = data["is_enabled"]
    problems = gateway_problems(g)
    if g.is_enabled and problems:
        raise BusinessRuleViolation(
            "Can't switch this provider on yet: " + "; ".join(problems) + ".", code="incomplete_settings")
    g.save()
    audit.record(action="config.gateway_updated", entity_type="PaymentGateway", entity_id=g.pk, actor=actor,
                 before=before, after=_gateway_snapshot(g), request=request)
    return g


def sms_settings():
    obj, _ = SmsGateway.objects.get_or_create(pk=1)
    return obj


@transaction.atomic
def save_sms(data, *, actor, request=None):
    s = SmsGateway.objects.select_for_update().get_or_create(pk=1)[0]
    before = {"is_enabled": s.is_enabled, "base_url": s.base_url, "sender_id": s.sender_id, "api_key_set": bool(s.api_key)}
    for name in ("base_url", "sender_id"):
        if name in data:
            setattr(s, name, data[name])
    if data.get("api_key"):
        s.api_key = encrypt(data["api_key"])
    if "is_enabled" in data:
        s.is_enabled = data["is_enabled"]
    if s.is_enabled and (not s.api_key or not s.sender_id):
        raise BusinessRuleViolation("Can't switch SMS on yet: the API key and sender ID are needed.",
                                    code="incomplete_settings")
    s.save()
    audit.record(action="config.sms_updated", entity_type="SmsGateway", entity_id=s.pk, actor=actor, before=before,
                 after={"is_enabled": s.is_enabled, "base_url": s.base_url, "sender_id": s.sender_id,
                        "api_key_set": bool(s.api_key)}, request=request)
    return s


def active_sms():
    """The SMS account to use, or None when SMS is switched off or unfinished."""
    s = SmsGateway.objects.filter(pk=1, is_enabled=True).first()
    return s if s and s.api_key and s.sender_id else None


# --- M-Pesa (Safaricom Daraja) -----------------------------------------------------------------

MPESA_MODES = ("OFF", "SANDBOX", "LIVE")
# Daraja refuses callback URLs that contain these words (in any case).
DARAJA_BLOCKED_WORDS = ("mpesa", "m-pesa", "safaricom", "exec", "exe", "cmd", "cme", "sql", "query")
MPESA_SECRETS = ("consumer_secret", "passkey", "b2c_security_credential")
MPESA_PLAIN = ("account_type", "shortcode", "till_number", "consumer_key", "callback_base_url",
               "b2c_shortcode", "b2c_initiator")


def mpesa_rows():
    """The sandbox and live rows, saved or not, in that order."""
    saved = {m.environment: m for m in MpesaConfig.objects.all()}
    return [saved.get(env) or MpesaConfig(environment=env) for env in PaymentGateway.Environment.values]


def mpesa_url_problems(url, environment):
    if not url:
        return []
    problems = []
    parsed = urlparse(url)
    if environment == PaymentGateway.Environment.LIVE and parsed.scheme != "https":
        problems.append("Safaricom only calls HTTPS addresses on live")
    blocked = [w for w in DARAJA_BLOCKED_WORDS if w in url.lower()]
    if blocked:
        problems.append(f"Safaricom rejects callback addresses containing \"{blocked[0]}\"")
    return problems


def mpesa_problems(m):
    """What stops this environment from taking deposits (STK push)."""
    problems = []
    if not m.consumer_key:
        problems.append("the consumer key is missing")
    if not m.consumer_secret:
        problems.append("the consumer secret is missing")
    if not m.shortcode:
        problems.append("the business shortcode is missing")
    if m.account_type == MpesaConfig.AccountType.TILL and not m.till_number:
        problems.append("the till number is missing")
    if not m.passkey:
        problems.append("the passkey is missing")
    if not m.callback_base_url:
        problems.append("the public address of this server is missing")
    problems.extend(mpesa_url_problems(m.callback_base_url, m.environment))
    return problems


def mpesa_payout_problems(m):
    """What stops this environment from paying out withdrawals (B2C). Deposits still work without it."""
    missing = []
    if not m.b2c_shortcode:
        missing.append("the B2C shortcode")
    if not m.b2c_initiator:
        missing.append("the initiator name")
    if not m.b2c_security_credential:
        missing.append("the security credential")
    return missing


def _mpesa_snapshot(m):
    return {"environment": m.environment, "is_active": m.is_active, "account_type": m.account_type,
            "shortcode": m.shortcode, "till_number": m.till_number, "consumer_key": m.consumer_key,
            "callback_base_url": m.callback_base_url, "b2c_shortcode": m.b2c_shortcode,
            "b2c_initiator": m.b2c_initiator, "consumer_secret_set": bool(m.consumer_secret),
            "passkey_set": bool(m.passkey), "b2c_security_credential_set": bool(m.b2c_security_credential)}


def _environment(value):
    env = str(value or "").upper()
    if env not in PaymentGateway.Environment.values:
        raise BusinessRuleViolation("Choose sandbox or live.", code="unknown_environment")
    return env


@transaction.atomic
def save_mpesa(environment, data, *, actor, request=None):
    env = _environment(environment)
    m = MpesaConfig.objects.select_for_update().filter(environment=env).first() or MpesaConfig(environment=env)
    before = _mpesa_snapshot(m)
    for name in MPESA_PLAIN:
        if name in data:
            setattr(m, name, (data[name] or "").strip())
    # A blank secret means "keep the one already saved".
    for name in MPESA_SECRETS:
        if data.get(name):
            setattr(m, name, encrypt(data[name].strip()))
    if not m.callback_token:
        # Hex only: Daraja rejects callback URLs containing words such as "exe" or "sql".
        m.callback_token = encrypt(secrets.token_hex(24))
    problems = mpesa_problems(m)
    if m.is_active and problems:
        raise BusinessRuleViolation(
            "M-Pesa is using these settings, so they must stay complete: " + "; ".join(problems) + ".",
            code="incomplete_settings")
    m.save()
    audit.record(action="config.mpesa_updated", entity_type="MpesaConfig", entity_id=m.pk, actor=actor,
                 before=before, after=_mpesa_snapshot(m), request=request)
    return m


@transaction.atomic
def set_mpesa_mode(mode, *, actor, request=None):
    """Switch M-Pesa off, or on with the sandbox or the live credentials."""
    mode = str(mode or "").upper()
    if mode not in MPESA_MODES:
        raise BusinessRuleViolation("Choose Off, Sandbox or Live.", code="unknown_mode")
    rows = {m.environment: m for m in MpesaConfig.objects.select_for_update()}
    before = next((env for env, m in rows.items() if m.is_active), "OFF")
    if mode != "OFF":
        m = rows.get(mode)
        if m is None:
            raise BusinessRuleViolation(f"Save the {mode.lower()} credentials first.", code="incomplete_settings")
        problems = mpesa_problems(m)
        if problems:
            raise BusinessRuleViolation(
                f"Can't use the {mode.lower()} settings yet: " + "; ".join(problems) + ".",
                code="incomplete_settings")
    for env, m in rows.items():
        should = env == mode
        if m.is_active != should:
            m.is_active = should
            m.save(update_fields=["is_active", "updated_at"])
    audit.record(action="config.mpesa_mode_changed", entity_type="MpesaConfig", entity_id="mode", actor=actor,
                 before={"mode": before}, after={"mode": mode}, request=request)
    return mode


def mpesa_mode():
    m = MpesaConfig.objects.filter(is_active=True).first()
    return m.environment if m else "OFF"


def env_mpesa_settings():
    """The MPESA_* values from .env, or None when they're incomplete."""
    cfg = getattr(settings, "MPESA", {}) or {}
    required = ("CONSUMER_KEY", "CONSUMER_SECRET", "SHORTCODE", "PASSKEY", "CALLBACK_BASE_URL", "CALLBACK_TOKEN")
    if not all(cfg.get(k) for k in required):
        return None
    env = "sandbox" if str(cfg.get("ENVIRONMENT", "sandbox")).lower() == "sandbox" else "production"
    return {**cfg, "ENVIRONMENT": env, "TRANSACTION_TYPE": "CustomerPayBillOnline", "PARTY_B": cfg["SHORTCODE"],
            "SOURCE": "env"}


def mpesa_settings_from(m):
    """A saved row as the dictionary the M-Pesa provider reads."""
    till = m.account_type == MpesaConfig.AccountType.TILL
    return {
        "ENVIRONMENT": "sandbox" if m.environment == PaymentGateway.Environment.SANDBOX else "production",
        "CONSUMER_KEY": m.consumer_key, "CONSUMER_SECRET": m.secret(), "SHORTCODE": m.shortcode,
        "PASSKEY": m.pass_key(), "CALLBACK_BASE_URL": m.callback_base_url, "CALLBACK_TOKEN": m.token(),
        "TRANSACTION_TYPE": "CustomerBuyGoodsOnline" if till else "CustomerPayBillOnline",
        "PARTY_B": m.till_number if till else m.shortcode,
        "B2C_SHORTCODE": m.b2c_shortcode, "B2C_INITIATOR": m.b2c_initiator,
        "B2C_SECURITY_CREDENTIAL": m.security_credential(), "SOURCE": m.environment,
    }


def mpesa_settings():
    """
    What M-Pesa payments use: the environment switched on in the admin screen,
    otherwise the MPESA_* values in .env, otherwise None (M-Pesa unavailable).
    """
    m = MpesaConfig.objects.filter(is_active=True).first()
    if m is not None and not mpesa_problems(m):
        return mpesa_settings_from(m)
    return env_mpesa_settings()


def mpesa_callback_tokens():
    """Every token a genuine Daraja callback may carry. Both environments count, so a sandbox
    payment still in flight settles after switching to live."""
    tokens = [m.token() for m in MpesaConfig.objects.exclude(callback_token="")]
    env_token = (getattr(settings, "MPESA", {}) or {}).get("CALLBACK_TOKEN", "")
    return [t for t in [*tokens, env_token] if t]


# --- Outgoing mail ---------------------------------------------------------------------------

def mail_settings():
    obj, _ = MailSettings.objects.get_or_create(pk=1)
    return obj


def mail_problems(m):
    problems = []
    if not m.host:
        problems.append("the mail server is missing")
    if not m.port:
        problems.append("the port is missing")
    if not m.from_email:
        problems.append("the sender address is missing")
    if m.username and not m.password:
        problems.append("the password is missing")
    return problems


def _mail_snapshot(m):
    return {"is_enabled": m.is_enabled, "host": m.host, "port": m.port, "security": m.security,
            "username": m.username, "from_email": m.from_email, "from_name": m.from_name, "reply_to": m.reply_to,
            "notification_emails": m.notification_emails, "password_set": bool(m.password)}


@transaction.atomic
def save_mail(data, *, actor, request=None):
    m = MailSettings.objects.select_for_update().get_or_create(pk=1)[0]
    before = _mail_snapshot(m)
    for name in ("host", "security", "username", "from_email", "from_name", "reply_to"):
        if name in data:
            setattr(m, name, (data[name] or "").strip())
    for name in ("port", "notification_emails"):
        if name in data:
            setattr(m, name, data[name])
    if data.get("clear_password"):
        m.password = ""
    elif data.get("password"):
        m.password = encrypt(data["password"])
    if "is_enabled" in data:
        m.is_enabled = data["is_enabled"]
    problems = mail_problems(m)
    if m.is_enabled and problems:
        raise BusinessRuleViolation("Can't switch email on yet: " + "; ".join(problems) + ".",
                                    code="incomplete_settings")
    m.save()
    audit.record(action="config.mail_updated", entity_type="MailSettings", entity_id=m.pk, actor=actor,
                 before=before, after=_mail_snapshot(m), request=request)
    return m


def active_mail():
    """The mail server to use, or None to fall back to the server's EMAIL_* settings."""
    m = MailSettings.objects.filter(pk=1, is_enabled=True).first()
    return m if m and not mail_problems(m) else None
