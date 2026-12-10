"""M-Pesa (sandbox and live), TalkSasa and mail server settings saved from the admin screen.

Run with:  pytest tests/test_integrations_settings.py
"""
import json
import smtplib
from unittest import mock

from cryptography.fernet import Fernet
from django.core import mail
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.models import AdminLevel
from apps.authentication.models import OneTimeCode
from apps.payments.providers import MpesaProvider, available_providers
from apps.platform_config import services
from apps.platform_config.models import MpesaConfig, SmsGateway
from apps.platform_config.talksasa import SmsError, send_one

from .helpers import login, make_admin, ready_borrower

TEST_KEY = Fernet.generate_key().decode()
NO_ENV_MPESA = {"ENVIRONMENT": "sandbox", "CONSUMER_KEY": "", "CONSUMER_SECRET": "", "SHORTCODE": "", "PASSKEY": "",
                "CALLBACK_BASE_URL": "", "CALLBACK_TOKEN": ""}
SANDBOX = {"consumer_key": "ck_sandbox", "consumer_secret": "cs_sandbox", "shortcode": "174379",
           "passkey": "pk_sandbox", "callback_base_url": "https://trustcircle.co.ke"}
LIVE = {"consumer_key": "ck_live", "consumer_secret": "cs_live", "shortcode": "4012345", "passkey": "pk_live",
        "callback_base_url": "https://trustcircle.co.ke", "b2c_shortcode": "3012345", "b2c_initiator": "api_op",
        "b2c_security_credential": "encrypted-credential"}
MAIL = {"host": "smtp.example.com", "port": 587, "security": "TLS", "username": "no-reply@trustcircle.co.ke",
        "password": "app-password", "from_email": "no-reply@trustcircle.co.ke", "from_name": "TrustCircle"}


class FakeResponse:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@override_settings(FIELD_ENCRYPTION_KEY=TEST_KEY, MPESA=NO_ENV_MPESA)
class MpesaSettingsTests(TestCase):
    def setUp(self):
        self.admin = make_admin("super.config@example.com", AdminLevel.SUPER)
        self.client = login(APIClient(), self.admin)

    def put(self, path, body):
        return self.client.put(f"/api/v1/admin/integrations/{path}", body, format="json")

    def test_only_super_admins_can_open_the_screen(self):
        ops = make_admin("ops.config@example.com", AdminLevel.OPERATIONS)
        self.assertEqual(login(APIClient(), ops).get("/api/v1/admin/integrations/").status_code, 403)
        data = self.client.get("/api/v1/admin/integrations/").json()
        self.assertEqual(data["mpesa"]["mode"], "OFF")
        self.assertEqual([e["environment"] for e in data["mpesa"]["environments"]], ["SANDBOX", "LIVE"])
        self.assertIn("mail", data)

    def test_secrets_are_stored_encrypted_and_never_returned(self):
        res = self.put("mpesa/sandbox/", SANDBOX)
        self.assertEqual(res.status_code, 200, res.content)
        row = MpesaConfig.objects.get(environment="SANDBOX")
        self.assertNotIn("cs_sandbox", row.consumer_secret)
        self.assertEqual(row.secret(), "cs_sandbox")
        self.assertTrue(row.token())  # callback token generated
        body = self.client.get("/api/v1/admin/integrations/").content.decode()
        for secret in ("cs_sandbox", "pk_sandbox", row.token()):
            self.assertNotIn(secret, body)

    def test_blank_secret_keeps_the_saved_one(self):
        self.put("mpesa/sandbox/", SANDBOX)
        self.put("mpesa/sandbox/", {"shortcode": "174379", "consumer_secret": "", "passkey": ""})
        row = MpesaConfig.objects.get(environment="SANDBOX")
        self.assertEqual((row.secret(), row.pass_key()), ("cs_sandbox", "pk_sandbox"))

    def test_incomplete_settings_cannot_be_switched_on(self):
        self.put("mpesa/sandbox/", {"consumer_key": "ck_only"})
        res = self.put("mpesa/", {"mode": "SANDBOX"})
        self.assertEqual(res.status_code, 422)
        self.assertEqual(res.json()["error"]["code"], "incomplete_settings")
        self.assertIsNone(services.mpesa_settings())

    def test_callback_addresses_safaricom_rejects_are_flagged(self):
        self.put("mpesa/live/", {**LIVE, "callback_base_url": "http://mpesa.trustcircle.co.ke"})
        problems = services.mpesa_problems(MpesaConfig.objects.get(environment="LIVE"))
        self.assertTrue(any("HTTPS" in p for p in problems))
        self.assertTrue(any("mpesa" in p for p in problems))

    def test_switching_between_sandbox_and_live(self):
        self.put("mpesa/sandbox/", SANDBOX)
        self.put("mpesa/live/", LIVE)
        self.assertEqual(self.put("mpesa/", {"mode": "SANDBOX"}).status_code, 200)
        cfg = services.mpesa_settings()
        self.assertEqual((cfg["ENVIRONMENT"], cfg["SHORTCODE"]), ("sandbox", "174379"))
        self.assertIn({"code": "MPESA", "label": "M-Pesa (test)", "payout": True}, available_providers())

        self.assertEqual(self.put("mpesa/", {"mode": "LIVE"}).status_code, 200)
        self.assertEqual(MpesaConfig.objects.filter(is_active=True).count(), 1)
        provider = MpesaProvider()
        self.assertEqual(provider.base, "https://api.safaricom.co.ke")
        self.assertEqual(provider.cfg["B2C_INITIATOR"], "api_op")

        self.assertEqual(self.put("mpesa/", {"mode": "OFF"}).status_code, 200)
        self.assertNotIn("MPESA", [p["code"] for p in available_providers()])

    def test_active_settings_must_stay_complete(self):
        self.put("mpesa/sandbox/", SANDBOX)
        self.put("mpesa/", {"mode": "SANDBOX"})
        res = self.put("mpesa/sandbox/", {"shortcode": ""})
        self.assertEqual(res.status_code, 422)

    @override_settings(MPESA={**NO_ENV_MPESA, "CONSUMER_KEY": "k", "CONSUMER_SECRET": "s", "SHORTCODE": "600000",
                              "PASSKEY": "p", "CALLBACK_BASE_URL": "https://x.example", "CALLBACK_TOKEN": "envtoken"})
    def test_env_settings_still_work_while_switched_off_here(self):
        cfg = services.mpesa_settings()
        self.assertEqual((cfg["SOURCE"], cfg["SHORTCODE"]), ("env", "600000"))
        self.assertEqual(self.client.get("/api/v1/admin/integrations/").json()["mpesa"]["env_fallback"]["shortcode"],
                         "600000")

    def test_stk_push_uses_a_callback_address_daraja_accepts(self):
        self.put("mpesa/sandbox/", {**SANDBOX, "account_type": "TILL", "shortcode": "174379", "till_number": "600111"})
        self.put("mpesa/", {"mode": "SANDBOX"})
        sent = []

        def fake_urlopen(req, timeout=None):
            sent.append(req)
            if "oauth" in req.full_url:
                return FakeResponse({"access_token": "tok"})
            return FakeResponse({"ResponseCode": "0", "CheckoutRequestID": "ws_CO_123"})

        with mock.patch("apps.payments.providers.urllib.request.urlopen", fake_urlopen):
            ref = MpesaProvider().stk_push(phone="+254712345678", amount=10, account_reference="P2PTEST")
        self.assertEqual(ref, "ws_CO_123")
        self.assertTrue(sent[0].full_url.startswith("https://sandbox.safaricom.co.ke/oauth/"))
        payload = json.loads(sent[1].data)
        self.assertEqual(payload["TransactionType"], "CustomerBuyGoodsOnline")
        self.assertEqual((payload["BusinessShortCode"], payload["PartyB"]), ("174379", "600111"))
        self.assertTrue(payload["CallBackURL"].startswith("https://trustcircle.co.ke/api/v1/payments/callbacks/stk/?token="))
        self.assertNotIn("mpesa", payload["CallBackURL"].lower())

    def test_callbacks_need_a_saved_token_from_either_environment(self):
        self.put("mpesa/sandbox/", SANDBOX)
        self.put("mpesa/live/", LIVE)
        self.put("mpesa/", {"mode": "LIVE"})
        sandbox_token = MpesaConfig.objects.get(environment="SANDBOX").token()
        body = {"Body": {"stkCallback": {"CheckoutRequestID": "unknown", "ResultCode": 1032, "ResultDesc": "Cancelled"}}}
        anon = APIClient()
        bad = anon.post("/api/v1/payments/callbacks/stk/?token=wrong", body, format="json")
        self.assertEqual(bad.status_code, 403)
        # A sandbox payment still in flight after switching to live is accepted.
        good = anon.post(f"/api/v1/payments/callbacks/stk/?token={sandbox_token}", body, format="json")
        self.assertEqual(good.status_code, 200)
        old_path = anon.post(f"/api/v1/payments/mpesa/callback/?token={sandbox_token}", body, format="json")
        self.assertEqual(old_path.status_code, 200)

    def test_check_keys_reports_a_refused_secret(self):
        self.put("mpesa/sandbox/", SANDBOX)
        import urllib.error

        def refuse(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, None)

        with mock.patch("apps.payments.providers.urllib.request.urlopen", refuse):
            res = self.client.post("/api/v1/admin/integrations/mpesa/sandbox/test/", {}, format="json")
        self.assertEqual(res.status_code, 422)
        self.assertIn("consumer key or secret", res.json()["error"]["message"])


@override_settings(FIELD_ENCRYPTION_KEY=TEST_KEY)
class MailSettingsTests(TestCase):
    def setUp(self):
        self.admin = make_admin("super.mail@example.com", AdminLevel.SUPER)
        self.client = login(APIClient(), self.admin)

    def put(self, body):
        return self.client.put("/api/v1/admin/integrations/mail/", body, format="json")

    def test_cannot_switch_on_without_a_server(self):
        res = self.put({"is_enabled": True})
        self.assertEqual(res.status_code, 422)

    def test_password_is_encrypted_and_write_only(self):
        self.assertEqual(self.put({**MAIL, "is_enabled": True}).status_code, 200)
        m = services.mail_settings()
        self.assertNotIn("app-password", m.password)
        self.assertEqual(m.secret(), "app-password")
        self.assertNotIn("app-password", self.client.get("/api/v1/admin/integrations/").content.decode())

    def test_test_email_goes_through_the_saved_server(self):
        self.put(MAIL)  # saved but not switched on yet
        res = self.client.post("/api/v1/admin/integrations/mail/test/", {"to": "me@example.com"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(mail.outbox[-1].from_email, "TrustCircle <no-reply@trustcircle.co.ke>")
        self.assertEqual(mail.outbox[-1].to, ["me@example.com"])

    def test_verification_codes_use_the_saved_server(self):
        self.put({**MAIL, "is_enabled": True, "reply_to": "support@trustcircle.co.ke"})
        user = ready_borrower(email="verify.me@example.com")
        user.is_email_verified = False
        user.save()
        res = login(APIClient(), user).post("/api/v1/auth/otp/request/", {"channel": "EMAIL"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        sent = mail.outbox[-1]
        self.assertEqual(sent.from_email, "TrustCircle <no-reply@trustcircle.co.ke>")
        self.assertEqual(sent.reply_to, ["support@trustcircle.co.ke"])
        self.assertRegex(sent.body, r"\b\d{6}\b")
        self.assertEqual(sent.alternatives[0][1], "text/html")

    def test_a_failed_send_is_reported_and_the_code_is_not_kept(self):
        self.put({**MAIL, "is_enabled": True})
        user = ready_borrower(email="verify.fail@example.com")
        user.is_email_verified = False
        user.save()
        with mock.patch("apps.platform_config.mailer.EmailMultiAlternatives.send",
                        side_effect=smtplib.SMTPAuthenticationError(535, b"bad credentials")):
            res = login(APIClient(), user).post("/api/v1/auth/otp/request/", {"channel": "EMAIL"}, format="json")
        self.assertEqual(res.status_code, 422)
        self.assertEqual(res.json()["error"]["code"], "delivery_failed")
        self.assertFalse(OneTimeCode.objects.filter(user=user).exists())

    def test_notification_copies_follow_the_saved_switch(self):
        from apps.notifications.services import notify

        self.put({**MAIL, "is_enabled": True, "notification_emails": False})
        user = ready_borrower(email="notify.me@example.com")
        before = len(mail.outbox)
        with self.captureOnCommitCallbacks(execute=True):
            notify(user, "deposit_confirmed", "Deposit received", "KES 100 is in your wallet.")
        self.assertEqual(len(mail.outbox), before)

        self.put({"notification_emails": True})
        with self.captureOnCommitCallbacks(execute=True):
            notify(user, "deposit_confirmed", "Deposit received", "KES 200 is in your wallet.")
        self.assertEqual(mail.outbox[-1].from_email, "TrustCircle <no-reply@trustcircle.co.ke>")


@override_settings(FIELD_ENCRYPTION_KEY=TEST_KEY)
class TalkSasaTests(TestCase):
    def setUp(self):
        services.save_sms({"api_key": "ts_key", "sender_id": "TRUSTCIRCLE"}, actor=None)
        self.cfg = SmsGateway.objects.get(pk=1)

    def test_an_error_in_the_reply_body_is_a_failure(self):
        reply = FakeResponse({"status": "error", "message": "Sender ID not approved"})
        with mock.patch("apps.platform_config.talksasa.urllib.request.urlopen", return_value=reply):
            with self.assertRaisesMessage(SmsError, "Sender ID not approved"):
                send_one(self.cfg, "+254712345678", "hello")

    def test_check_connection_reports_the_balance(self):
        admin = make_admin("super.sms@example.com", AdminLevel.SUPER)
        reply = FakeResponse({"status": "success", "data": {"remaining_balance": "KES 1,250"}})
        with mock.patch("apps.platform_config.talksasa.urllib.request.urlopen", return_value=reply):
            res = login(APIClient(), admin).post("/api/v1/admin/integrations/sms/check/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["balance"], "KES 1,250")


@override_settings(FIELD_ENCRYPTION_KEY=TEST_KEY)
class DepositProviderChoiceTests(TestCase):
    def test_wallet_accepts_every_listed_provider_code(self):
        user = ready_borrower(email="deposit.choice@example.com")
        res = login(APIClient(), user).post("/api/v1/wallet/deposit/", {
            "amount": "500", "provider": "PAYSTACK", "idempotency_key": "dep-choice-1"}, format="json")
        # Not a validation error any more: the request reaches the provider check.
        self.assertEqual(res.status_code, 422, res.content)
        self.assertEqual(res.json()["error"]["code"], "provider_unavailable")
