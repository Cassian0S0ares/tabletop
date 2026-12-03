from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views
from .forms import SafePasswordResetForm

app_name = "accounts"
urlpatterns = [
    path("cadastro/", views.signup, name="signup"),
    path("entrar/", views.login_view, name="login"),
    path("sair/", views.logout_view, name="logout"),
    path("perfil/", views.profile, name="profile"),
    path("confirmar-email/pendente/", views.verification_pending, name="verification-pending"),
    path("confirmar-email/reenviar/", views.resend_verification, name="resend-verification"),
    path("confirmar-email/<str:token>/", views.verify_email, name="verify-email"),
    # Redefinição de senha (views do Django)
    path(
        "senha/esqueci/",
        auth_views.PasswordResetView.as_view(
            form_class=SafePasswordResetForm,
            template_name="registration/password_reset_form.html",
            email_template_name="registration/password_reset_email.txt",
            subject_template_name="registration/password_reset_subject.txt",
            success_url=reverse_lazy("accounts:password-reset-done"),
        ),
        name="password-reset",
    ),
    path(
        "senha/esqueci/enviado/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="registration/password_reset_done.html"
        ),
        name="password-reset-done",
    ),
    path(
        "senha/redefinir/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="registration/password_reset_confirm.html",
            success_url=reverse_lazy("accounts:password-reset-complete"),
        ),
        name="password-reset-confirm",
    ),
    path(
        "senha/redefinida/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="registration/password_reset_complete.html"
        ),
        name="password-reset-complete",
    ),
]
