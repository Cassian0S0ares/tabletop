from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import services
from .forms import EmailLoginForm, ProfileForm, SignUpForm


def _safe_next(request, default: str) -> str:
    target = request.POST.get("next") or request.GET.get("next") or ""
    allowed = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return target if target and allowed else default


def signup(request):
    if request.user.is_authenticated:
        return redirect("tables:list")
    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="apps.accounts.backends.EmailBackend")
        try:
            services.send_verification_email(user, request)
        except services.EmailDeliveryError:
            messages.warning(
                request,
                "Conta criada, mas não conseguimos enviar o e-mail de confirmação agora. "
                "Tente “Reenviar link” em instantes.",
            )
        else:
            messages.success(
                request, "Conta criada! Enviamos um link de confirmação para o seu e-mail."
            )
        return redirect(_safe_next(request, reverse("accounts:verification-pending")))
    return render(
        request, "accounts/signup.html", {"form": form, "next": request.GET.get("next", "")}
    )


def login_view(request):
    if request.user.is_authenticated:
        return redirect("tables:list")
    form = EmailLoginForm(request, request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.get_user(), backend="apps.accounts.backends.EmailBackend")
        return redirect(_safe_next(request, reverse("tables:list")))
    return render(
        request, "accounts/login.html", {"form": form, "next": request.GET.get("next", "")}
    )


@require_POST
def logout_view(request):
    logout(request)
    return redirect("accounts:login")


def verify_email(request, token: str):
    user = services.read_token(token)
    if user is None:
        return render(request, "accounts/verification_failed.html", status=400)
    services.mark_verified(user)
    messages.success(request, "E-mail confirmado. Tudo certo!")
    if request.user.is_authenticated:
        return redirect("tables:list")
    return redirect("accounts:login")


@login_required
def verification_pending(request):
    if request.user.email_verified:
        return redirect("tables:list")
    return render(request, "accounts/verification_pending.html")


@login_required
@require_POST
def resend_verification(request):
    if request.user.email_verified:
        return redirect("tables:list")
    try:
        services.send_verification_email(request.user, request, enforce_interval=True)
        messages.success(request, "Link reenviado. Confira sua caixa de entrada.")
    except services.ResendTooSoon as exc:
        messages.error(request, f"Aguarde {exc.wait_seconds} s para reenviar.")
    except services.EmailDeliveryError:
        messages.error(
            request, "Não foi possível enviar o e-mail agora. Tente novamente mais tarde."
        )
    return redirect("accounts:verification-pending")


@login_required
def profile(request):
    """Perfil (RF-006): nome de exibição e troca de senha (exige a senha atual)."""
    user = request.user
    which = request.POST.get("form") if request.method == "POST" else None
    profile_form = ProfileForm(
        request.POST if which == "profile" else None,
        initial={"display_name": user.display_name},
    )
    password_form = PasswordChangeForm(user, request.POST if which == "password" else None)
    if which == "profile" and profile_form.is_valid():
        services.rename_user(user, profile_form.cleaned_data["display_name"])
        messages.success(request, "Nome atualizado.")
        return redirect("accounts:profile")
    if which == "password" and password_form.is_valid():
        password_form.save()
        update_session_auth_hash(request, password_form.user)  # continua logado nesta sessão
        messages.success(request, "Senha alterada.")
        return redirect("accounts:profile")
    return render(
        request,
        "accounts/profile.html",
        {"profile_form": profile_form, "password_form": password_form},
    )
