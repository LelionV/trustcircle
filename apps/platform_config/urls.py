from django.urls import path

from . import views

urlpatterns = [
    path("admin/integrations/", views.IntegrationsView.as_view(), name="admin-integrations"),
    path("admin/integrations/gateways/<str:code>/", views.GatewayView.as_view(), name="admin-integration-gateway"),
    path("admin/integrations/mpesa/", views.MpesaModeView.as_view(), name="admin-integration-mpesa"),
    path("admin/integrations/mpesa/<str:environment>/", views.MpesaEnvironmentView.as_view(),
         name="admin-integration-mpesa-env"),
    path("admin/integrations/mpesa/<str:environment>/test/", views.MpesaTestView.as_view(),
         name="admin-integration-mpesa-test"),
    path("admin/integrations/sms/", views.SmsView.as_view(), name="admin-integration-sms"),
    path("admin/integrations/sms/test/", views.SmsTestView.as_view(), name="admin-integration-sms-test"),
    path("admin/integrations/sms/check/", views.SmsCheckView.as_view(), name="admin-integration-sms-check"),
    path("admin/integrations/mail/", views.MailView.as_view(), name="admin-integration-mail"),
    path("admin/integrations/mail/test/", views.MailTestView.as_view(), name="admin-integration-mail-test"),
]
