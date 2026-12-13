from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = 'user'

urlpatterns = [
    path("login/", views.user_login, name="login"),
    path("logout/", views.custom_logout, name="custom_logout"),
    path("register/", views.register, name="register"),
    path("verify_otp/", views.verify_otp, name="verify_otp"),
    path("resend_otp/", views.resend_otp, name="resend_otp"),
    path("forgot_password/", views.forgot_password, name="forgot_password"),
    path("reset_password/<str:token>/", views.reset_password, name="reset_password"),

    path("profile/", views.user_profile, name="user_profile"),
    path("my_purchases/", views.my_purchases, name="my_purchases"),
    path("settings/", views.account_settings, name="settings"),
    path("change_password/", views.change_password, name="change_password"),
    path("delete_account/", views.delete_account, name="delete_account"),

    # Old pages that are now part of the pages above
    path("overview/", RedirectView.as_view(pattern_name='user:user_profile')),
    path("academic_info/", RedirectView.as_view(pattern_name='user:user_profile')),
    path("login_success/", RedirectView.as_view(pattern_name='dashboard:dashboard')),
    path("registration_success/", RedirectView.as_view(pattern_name='dashboard:dashboard')),
]
