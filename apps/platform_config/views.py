"""
Administrator screens for M-Pesa, the other wallet providers, SMS and email.
Requires admin.config.manage (super administrators). Secret values are
write-only: the API only reports whether they are set.
"""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.views import APIView

from apps.common.api import ok
from apps.common.exceptions import BusinessRuleViolation
from apps.common.permissions import HasPlatformPermission

from . import services
from .models import MailSettings, MpesaConfig, PaymentGateway
from .talksasa import SmsError, check_account, send_bulk

DIGITS = r"^\d*$"
ONE_LINE = r"^[^\r\n]*$"


class GatewaySettingsSerializer(serializers.Serializer):
    is_enabled = serializers.BooleanField(required=False)
    environment = serializers.ChoiceField(choices=PaymentGateway.Environment.choices, required=False)
    public_key = serializers.CharField(max_length=255, required=False, allow_blank=True)
    callback_base_url = serializers.URLField(max_length=200, required=False, allow_blank=True)
    secret_key = serializers.CharField(max_length=500, required=False, allow_blank=True, write_only=True)
    webhook_secret = serializers.CharField(max_length=500, required=False, allow_blank=True, write_only=True)


class MpesaModeSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=services.MPESA_MODES)


class MpesaSettingsSerializer(serializers.Serializer):
    account_type = serializers.ChoiceField(choices=MpesaConfig.AccountType.choices, required=False)
    shortcode = serializers.RegexField(DIGITS, max_length=20, required=False, allow_blank=True,
                                       error_messages={"invalid": "Digits only."})
    till_number = serializers.RegexField(DIGITS, max_length=20, required=False, allow_blank=True,
                                         error_messages={"invalid": "Digits only."})
    consumer_key = serializers.CharField(max_length=255, required=False, allow_blank=True)
    consumer_secret = serializers.CharField(max_length=500, required=False, allow_blank=True, write_only=True)
    passkey = serializers.CharField(max_length=500, required=False, allow_blank=True, write_only=True)
    callback_base_url = serializers.URLField(max_length=200, required=False, allow_blank=True)
    b2c_shortcode = serializers.RegexField(DIGITS, max_length=20, required=False, allow_blank=True,
                                           error_messages={"invalid": "Digits only."})
    b2c_initiator = serializers.CharField(max_length=100, required=False, allow_blank=True)
    b2c_security_credential = serializers.CharField(max_length=4000, required=False, allow_blank=True,
                                                    write_only=True)


class MpesaTestSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="",
                                  help_text="Leave empty to only check the keys. With a number, sends a KES 1 prompt.")


class SmsSettingsSerializer(serializers.Serializer):
    is_enabled = serializers.BooleanField(required=False)
    base_url = serializers.URLField(max_length=200, required=False)
    sender_id = serializers.CharField(max_length=11, required=False, allow_blank=True)
    api_key = serializers.CharField(max_length=500, required=False, allow_blank=True, write_only=True)


class SmsTestSerializer(serializers.Serializer):
    phones = serializers.ListField(child=serializers.CharField(max_length=20), min_length=1, max_length=50)
    message = serializers.CharField(max_length=480)


class MailSettingsSerializer(serializers.Serializer):
    is_enabled = serializers.BooleanField(required=False)
    host = serializers.RegexField(r"^[A-Za-z0-9.-]*$", max_length=255, required=False, allow_blank=True,
                                  error_messages={"invalid": "Just the server name, e.g. smtp.gmail.com."})
    port = serializers.IntegerField(min_value=1, max_value=65535, required=False)
    security = serializers.ChoiceField(choices=MailSettings.Security.choices, required=False)
    username = serializers.CharField(max_length=255, required=False, allow_blank=True)
    password = serializers.CharField(max_length=500, required=False, allow_blank=True, write_only=True,
                                     trim_whitespace=False)
    clear_password = serializers.BooleanField(required=False, write_only=True)
    from_email = serializers.EmailField(required=False, allow_blank=True)
    from_name = serializers.RegexField(ONE_LINE, max_length=100, required=False, allow_blank=True)
    reply_to = serializers.EmailField(required=False, allow_blank=True)
    notification_emails = serializers.BooleanField(required=False)


class MailTestSerializer(serializers.Serializer):
    to = serializers.EmailField()


def gateway_out(g):
    return {
        "code": g.code, "label": g.get_code_display(), "is_enabled": g.is_enabled,
        "environment": g.environment, "public_key": g.public_key, "callback_base_url": g.callback_base_url,
        "secret_set": bool(g.secret_key), "webhook_secret_set": bool(g.webhook_secret),
        "webhook_url": (g.callback_base_url.rstrip("/") + g.webhook_path) if g.callback_base_url else "",
        "note": services.GATEWAY_NOTES[g.code], "problems": services.gateway_problems(g),
    }


def mpesa_env_out(m):
    from apps.payments.providers import MPESA_CALLBACK_PATHS

    base = m.callback_base_url.rstrip("/")
    return {
        "environment": m.environment, "label": m.get_environment_display(), "saved": bool(m.pk),
        "is_active": m.is_active, "account_type": m.account_type, "shortcode": m.shortcode,
        "till_number": m.till_number, "consumer_key": m.consumer_key, "callback_base_url": m.callback_base_url,
        "b2c_shortcode": m.b2c_shortcode, "b2c_initiator": m.b2c_initiator,
        "consumer_secret_set": bool(m.consumer_secret), "passkey_set": bool(m.passkey),
        "b2c_security_credential_set": bool(m.b2c_security_credential),
        "problems": services.mpesa_problems(m), "payout_missing": services.mpesa_payout_problems(m),
        # Shown for reference only; the secret token is added when requests are sent and is never displayed.
        "callback_urls": {"payments": base + MPESA_CALLBACK_PATHS["callback"],
                          "payouts": base + MPESA_CALLBACK_PATHS["b2c-result"]} if base else None,
        "updated_at": m.updated_at,
    }


def mpesa_out():
    env_cfg = services.env_mpesa_settings()
    return {
        "mode": services.mpesa_mode(),
        "env_fallback": ({"environment": env_cfg["ENVIRONMENT"], "shortcode": env_cfg["SHORTCODE"]}
                         if env_cfg else None),
        "environments": [mpesa_env_out(m) for m in services.mpesa_rows()],
    }


def sms_out(s):
    return {"is_enabled": s.is_enabled, "base_url": s.base_url, "sender_id": s.sender_id,
            "api_key_set": bool(s.api_key)}


def mail_out(m):
    backend = getattr(settings, "EMAIL_BACKEND", "")
    return {
        "is_enabled": m.is_enabled, "host": m.host, "port": m.port, "security": m.security,
        "username": m.username, "password_set": bool(m.password), "from_email": m.from_email,
        "from_name": m.from_name, "reply_to": m.reply_to, "notification_emails": m.notification_emails,
        "problems": services.mail_problems(m),
        # What happens while this is off: "console" (printed in the server log), "smtp" (.env settings), ...
        "fallback": backend.rsplit(".", 2)[-2] if backend.count(".") >= 2 else backend,
        "fallback_from": settings.DEFAULT_FROM_EMAIL,
    }


class _ConfigView(APIView):
    permission_classes = [HasPlatformPermission]
    required_permission = "admin.config.manage"


class IntegrationsView(_ConfigView):
    @extend_schema(tags=["configuration"])
    def get(self, request):
        return ok({
            "mpesa": mpesa_out(),
            "gateways": [gateway_out(g) for g in services.gateway_rows()],
            "sms": sms_out(services.sms_settings()),
            "mail": mail_out(services.mail_settings()),
        })


class GatewayView(_ConfigView):
    @extend_schema(tags=["configuration"], request=GatewaySettingsSerializer)
    def put(self, request, code):
        serializer = GatewaySettingsSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        g = services.save_gateway(code, serializer.validated_data, actor=request.user, request=request)
        return ok(gateway_out(g))


class MpesaModeView(_ConfigView):
    """Switch M-Pesa off, or on with the sandbox or live credentials."""

    @extend_schema(tags=["configuration"], request=MpesaModeSerializer)
    def put(self, request):
        serializer = MpesaModeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.set_mpesa_mode(serializer.validated_data["mode"], actor=request.user, request=request)
        return ok(mpesa_out())


class MpesaEnvironmentView(_ConfigView):
    """Save the sandbox or live credentials. Blank secrets keep the saved ones."""

    @extend_schema(tags=["configuration"], request=MpesaSettingsSerializer)
    def put(self, request, environment):
        serializer = MpesaSettingsSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        m = services.save_mpesa(environment, serializer.validated_data, actor=request.user, request=request)
        return ok(mpesa_env_out(m))


class MpesaTestView(_ConfigView):
    """
    Check saved credentials for one environment, whether or not it is in use.
    Without a phone number, asks Daraja for an access token (moves no money).
    With one, sends a KES 1 payment prompt to that phone.
    """

    @extend_schema(tags=["configuration"], request=MpesaTestSerializer)
    def post(self, request, environment):
        from apps.common.phone import normalize_phone
        from apps.payments.providers import MpesaProvider, ProviderError

        serializer = MpesaTestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        env = str(environment).upper()
        m = MpesaConfig.objects.filter(environment=env).first()
        if m is None or not (m.consumer_key and m.consumer_secret):
            raise BusinessRuleViolation("Save the consumer key and secret first.", code="incomplete_settings")
        phone = serializer.validated_data["phone"].strip()
        if phone:
            try:
                phone = normalize_phone(phone)
            except Exception as exc:  # noqa: BLE001
                raise BusinessRuleViolation("Enter a valid Kenyan phone number.", code="invalid_phone") from exc
            problems = services.mpesa_problems(m)
            if problems:
                raise BusinessRuleViolation("Finish these first: " + "; ".join(problems) + ".",
                                            code="incomplete_settings")
        try:
            provider = MpesaProvider(services.mpesa_settings_from(m))
            if not phone:
                provider.check_credentials()
                return ok({"ok": True, "message": f"Connected to the {m.get_environment_display().lower()} "
                                                  "M-Pesa API. The consumer key and secret work."})
            reference = provider.stk_push(phone=phone, amount=1, account_reference="TEST", description="Test")
        except ProviderError as exc:
            raise BusinessRuleViolation(str(exc), code="mpesa_error") from exc
        except ImproperlyConfigured as exc:
            raise BusinessRuleViolation(str(exc), code="cannot_decrypt") from exc
        return ok({"ok": True, "reference": reference,
                   "message": f"Payment prompt for KES 1 sent to {phone}. Enter the PIN on that phone to finish."})


class SmsView(_ConfigView):
    @extend_schema(tags=["configuration"], request=SmsSettingsSerializer)
    def put(self, request):
        serializer = SmsSettingsSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        s = services.save_sms(serializer.validated_data, actor=request.user, request=request)
        return ok(sms_out(s))


def _saved_sms():
    s = services.sms_settings()
    if not s.api_key or not s.sender_id:
        raise BusinessRuleViolation("Save the API key and sender ID first.", code="sms_incomplete")
    return s


class SmsTestView(_ConfigView):
    """Sends one message to each number listed, through the saved TalkSasa account (on or not yet)."""

    @extend_schema(tags=["configuration"], request=SmsTestSerializer)
    def post(self, request):
        serializer = SmsTestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cfg = _saved_sms()
        try:
            return ok(send_bulk(cfg, serializer.validated_data["phones"], serializer.validated_data["message"]))
        except ImproperlyConfigured as exc:
            raise BusinessRuleViolation(str(exc), code="cannot_decrypt") from exc


class SmsCheckView(_ConfigView):
    """Confirms the saved TalkSasa API key works, and shows the balance when TalkSasa reports one."""

    @extend_schema(tags=["configuration"], request=None)
    def post(self, request):
        s = services.sms_settings()
        if not s.api_key:
            raise BusinessRuleViolation("Save the API key first.", code="sms_incomplete")
        try:
            return ok(check_account(s))
        except SmsError as exc:
            raise BusinessRuleViolation(str(exc), code="sms_error") from exc
        except ImproperlyConfigured as exc:
            raise BusinessRuleViolation(str(exc), code="cannot_decrypt") from exc


class MailView(_ConfigView):
    @extend_schema(tags=["configuration"], request=MailSettingsSerializer)
    def put(self, request):
        serializer = MailSettingsSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        m = services.save_mail(serializer.validated_data, actor=request.user, request=request)
        return ok(mail_out(m))


class MailTestView(_ConfigView):
    """Sends a test email through the saved mail server, whether or not it is switched on yet."""

    @extend_schema(tags=["configuration"], request=MailTestSerializer)
    def post(self, request):
        from .mailer import MailError, send_email

        serializer = MailTestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        m = services.mail_settings()
        problems = services.mail_problems(m)
        if problems:
            raise BusinessRuleViolation("Save the mail server first: " + "; ".join(problems) + ".",
                                        code="incomplete_settings")
        to = serializer.validated_data["to"]
        try:
            send_email("P2P Lend test email",
                       "This is a test from P2P Lend. Your mail server settings work: verification codes and "
                       "notifications can be emailed.", [to], cfg=m)
        except MailError as exc:
            raise BusinessRuleViolation(str(exc), code="email_failed") from exc
        return ok({"ok": True, "message": f"Test email sent to {to}. Check the inbox (and the spam folder)."})
