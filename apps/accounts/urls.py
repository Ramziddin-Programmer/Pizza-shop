from django.urls import path
from django.views.generic import RedirectView

from apps.orders import customer

from . import otp_views, phone_views, views

app_name = "accounts"

urlpatterns = [
    path("auth/login/", views.login_view, name="login"),
    path("auth/signup/", views.signup_view, name="signup"),
    path("auth/password-reset/", views.password_reset_view, name="password_reset"),
    path("auth/logout/", views.logout_view, name="logout"),
    path("auth/telegram/webapp/", views.telegram_webapp_login_view, name="telegram_webapp"),
    path("auth/telegram/widget/", views.telegram_widget_login_view, name="telegram_widget"),
    path("auth/google/", views.google_login_view, name="google_login"),
    path("auth/telegram/contact/", views.telegram_contact_view, name="telegram_contact"),
    path("auth/telegram/link/start/", views.telegram_link_start_view, name="telegram_link_start"),
    path("auth/telegram/link/poll/", views.telegram_link_poll_view, name="telegram_link_poll"),
    # Telefonni SMS kod bilan tasdiqlash (buyurtma berishdan oldin)
    path("auth/otp/send/", otp_views.otp_send_view, name="otp_send"),
    path("auth/otp/verify/", otp_views.otp_verify_view, name="otp_verify"),
    # Mijoz kirishi: telefon + SMS kod (kirish modali) va kabinetda raqamni almashtirish
    path("auth/phone/start/", phone_views.phone_start_view, name="phone_start"),
    path("auth/phone/verify/", phone_views.phone_verify_view, name="phone_verify"),
    path("profile/phone/send/", phone_views.phone_change_send_view, name="phone_change_send"),
    path("profile/phone/verify/", phone_views.phone_change_verify_view, name="phone_change_verify"),
    # Xodimlar uchun alohida kirish sahifasi (Super Admin, Menejer, Kuryer, Oshpaz ...)
    path("staff/login/", views.staff_login_view, name="staff_login"),
    path("staff/logout/", views.staff_logout_view, name="staff_logout"),
    path("auth/password/change/", views.password_change_view, name="password_change"),
    path("profile/link-email/", views.link_email_view, name="link_email"),
    path("auth/reset/<uidb64>/<token>/", views.ResetConfirmView.as_view(), name="password_reset_confirm"),
    path("auth/reset/done/", views.ResetCompleteView.as_view(), name="password_reset_complete"),
    path("profile/", customer.ProfileView.as_view(), name="profile"),
    path("profile/birthday/", customer.set_birthday_view, name="set_birthday"),
    path("profile/delete/", customer.delete_account_view, name="delete_account"),
    # Eski manzil: saqlangan havolalar buzilmasin
    path("account/", RedirectView.as_view(pattern_name="accounts:profile"), name="profile_old"),
]
