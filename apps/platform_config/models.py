"""
Settings an administrator changes from the web app: which wallet providers are
switched on and their keys, M-Pesa (Daraja) for sandbox and live, the TalkSasa
SMS account and the outgoing mail server. Secrets are stored encrypted
(apps.common.crypto) and are never sent back to the browser.
"""
from django.db import models

from apps.common.crypto import decrypt


class PaymentGateway(models.Model):
    class Code(models.TextChoices):
        INTASEND = "INTASEND", "IntaSend"
        PESAPAL = "PESAPAL", "Pesapal"
        PAYSTACK = "PAYSTACK", "Paystack"

    class Environment(models.TextChoices):
        SANDBOX = "SANDBOX", "Test (sandbox)"
        LIVE = "LIVE", "Live"

    code = models.CharField(max_length=12, choices=Code.choices, unique=True)
    is_enabled = models.BooleanField(default=False)
    environment = models.CharField(max_length=10, choices=Environment.choices, default=Environment.SANDBOX)
    public_key = models.CharField(max_length=255, blank=True,
                                  help_text="Publishable key. For Pesapal, the consumer key.")
    secret_key = models.TextField(blank=True, help_text="Encrypted at rest. For Pesapal, the consumer secret.")
    webhook_secret = models.TextField(blank=True,
                                      help_text="Encrypted at rest. For IntaSend, the webhook challenge.")
    callback_base_url = models.URLField(max_length=200, blank=True,
                                        help_text="Public address of this server, e.g. https://p2p.example.co.ke")
    extra = models.JSONField(default=dict, blank=True, help_text="Provider-generated values, e.g. Pesapal's IPN id.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return self.get_code_display()

    def secret(self) -> str:
        return decrypt(self.secret_key)

    def webhook(self) -> str:
        return decrypt(self.webhook_secret)

    @property
    def webhook_path(self) -> str:
        return f"/api/v1/payments/webhooks/{self.code.lower()}/"


class SmsGateway(models.Model):
    """A single row (pk=1): the TalkSasa account used for every SMS the platform sends."""

    is_enabled = models.BooleanField(default=False)
    base_url = models.URLField(max_length=200, default="https://bulksms.talksasa.com/api/v3/")
    sender_id = models.CharField(max_length=11, blank=True, help_text="Approved sender name, up to 11 characters.")
    api_key = models.TextField(blank=True, help_text="Encrypted at rest.")
    updated_at = models.DateTimeField(auto_now=True)

    def key(self) -> str:
        return decrypt(self.api_key)


class MpesaConfig(models.Model):
    """
    Safaricom Daraja credentials, one row per environment (sandbox and live), so
    both can be kept and the administrator can switch between them. At most one
    row is active; payments use the active one.
    """

    class AccountType(models.TextChoices):
        PAYBILL = "PAYBILL", "Paybill"
        TILL = "TILL", "Buy Goods (till number)"

    environment = models.CharField(max_length=10, choices=PaymentGateway.Environment.choices, unique=True)
    is_active = models.BooleanField(default=False)
    account_type = models.CharField(max_length=10, choices=AccountType.choices, default=AccountType.PAYBILL)
    shortcode = models.CharField(max_length=20, blank=True,
                                 help_text="Paybill number, or for a till the store (head office) number from Daraja.")
    till_number = models.CharField(max_length=20, blank=True, help_text="Buy Goods only: the till customers pay.")
    consumer_key = models.CharField(max_length=255, blank=True)
    consumer_secret = models.TextField(blank=True, help_text="Encrypted at rest.")
    passkey = models.TextField(blank=True, help_text="Lipa na M-Pesa Online passkey. Encrypted at rest.")
    callback_base_url = models.URLField(max_length=200, blank=True,
                                        help_text="Public HTTPS address of this server, e.g. https://trustcircle.co.ke")
    callback_token = models.TextField(blank=True, help_text="Generated. Encrypted at rest. Guards the callback URLs.")
    b2c_shortcode = models.CharField(max_length=20, blank=True, help_text="Shortcode that pays withdrawals (B2C).")
    b2c_initiator = models.CharField(max_length=100, blank=True, help_text="API operator (initiator) username.")
    b2c_security_credential = models.TextField(blank=True, help_text="Encrypted at rest.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["environment"]

    def __str__(self):
        return f"M-Pesa ({self.get_environment_display()})"

    def secret(self) -> str:
        return decrypt(self.consumer_secret)

    def pass_key(self) -> str:
        return decrypt(self.passkey)

    def token(self) -> str:
        return decrypt(self.callback_token)

    def security_credential(self) -> str:
        return decrypt(self.b2c_security_credential)


class MailSettings(models.Model):
    """A single row (pk=1): the SMTP server used for verification codes and notification emails."""

    class Security(models.TextChoices):
        TLS = "TLS", "STARTTLS (usually port 587)"
        SSL = "SSL", "SSL/TLS (usually port 465)"
        NONE = "NONE", "None (not recommended)"

    is_enabled = models.BooleanField(default=False)
    host = models.CharField(max_length=255, blank=True)
    port = models.PositiveIntegerField(default=587)
    security = models.CharField(max_length=4, choices=Security.choices, default=Security.TLS)
    username = models.CharField(max_length=255, blank=True)
    password = models.TextField(blank=True, help_text="Encrypted at rest.")
    from_email = models.EmailField(blank=True)
    from_name = models.CharField(max_length=100, blank=True)
    reply_to = models.EmailField(blank=True)
    notification_emails = models.BooleanField(
        default=True, help_text="Also email copies of important notifications (deposits, withdrawals, defaults…).")
    updated_at = models.DateTimeField(auto_now=True)

    def secret(self) -> str:
        return decrypt(self.password)
