import re
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.accounts import services as account_services
from tests.conftest import PASSWORD, make_user

pytestmark = pytest.mark.django_db

SIGNUP = {
    "display_name": "Ana",
    "email": "ana@example.com",
    "password1": PASSWORD,
    "password2": PASSWORD,
}


def test_signup_creates_unverified_user_and_sends_email(client):
    resp = client.post(reverse("accounts:signup"), SIGNUP)
    assert resp.status_code == 302
    user = get_user_model().objects.get(email="ana@example.com")
    assert user.email_verified is False
    assert len(mail.outbox) == 1
    assert "/confirmar-email/" in mail.outbox[0].body
    assert "_auth_user_id" in client.session


def test_signup_email_is_case_insensitive_unique(client):
    make_user("ana@example.com")
    resp = client.post(reverse("accounts:signup"), {**SIGNUP, "email": "ANA@Example.com"})
    assert resp.status_code == 200
    assert "Já existe uma conta" in resp.content.decode()


@pytest.mark.parametrize("password", ["curta1", "12345678", "password"])
def test_signup_rejects_weak_passwords(client, password):
    resp = client.post(
        reverse("accounts:signup"), {**SIGNUP, "password1": password, "password2": password}
    )
    assert resp.status_code == 200
    assert "_auth_user_id" not in client.session


def test_signup_password_mismatch(client):
    resp = client.post(reverse("accounts:signup"), {**SIGNUP, "password2": "outra-senha-123"})
    assert resp.status_code == 200
    assert "não coincidem" in resp.content.decode()


def test_login_ok_and_case_insensitive_email(client):
    make_user("ana@example.com")
    resp = client.post(
        reverse("accounts:login"), {"email": "ANA@example.com", "password": PASSWORD}
    )
    assert resp.status_code == 302
    assert "_auth_user_id" in client.session


def test_login_error_message_is_generic(client):
    make_user("ana@example.com")
    wrong_pw = client.post(reverse("accounts:login"), {"email": "ana@example.com", "password": "x"})
    unknown = client.post(reverse("accounts:login"), {"email": "nao@existe.com", "password": "x"})
    assert "E-mail ou senha incorretos." in wrong_pw.content.decode()
    assert "E-mail ou senha incorretos." in unknown.content.decode()


def test_login_next_open_redirect_is_blocked(client):
    make_user("ana@example.com")
    resp = client.post(
        reverse("accounts:login"),
        {"email": "ana@example.com", "password": PASSWORD, "next": "https://evil.example/"},
    )
    assert resp.status_code == 302
    assert resp.url == reverse("tables:list")


def test_protected_page_redirects_to_login_with_next(client, table):
    resp = client.get(reverse("tables:detail", args=[table.pk]))
    assert resp.status_code == 302
    assert resp.url.startswith(reverse("accounts:login")) and "next=" in resp.url


def test_logout_requires_post(client, login, dm_user):
    login(dm_user)
    assert client.get(reverse("accounts:logout")).status_code == 405
    client.post(reverse("accounts:logout"))
    assert "_auth_user_id" not in client.session


def test_verification_link_marks_user_verified(client):
    user = make_user("ana@example.com", verified=False)
    token = account_services.make_token(user)
    resp = client.get(reverse("accounts:verify-email", args=[token]))
    assert resp.status_code == 302
    user.refresh_from_db()
    assert user.email_verified is True


def test_verification_link_tampered_or_expired(client, settings):
    user = make_user("ana@example.com", verified=False)
    token = account_services.make_token(user)
    assert client.get(reverse("accounts:verify-email", args=[token + "x"])).status_code == 400
    settings.EMAIL_VERIFICATION_MAX_AGE = -1  # tudo expira
    assert client.get(reverse("accounts:verify-email", args=[token])).status_code == 400
    user.refresh_from_db()
    assert user.email_verified is False


def test_verification_token_invalid_after_email_change():
    user = make_user("ana@example.com", verified=False)
    token = account_services.make_token(user)
    user.email = "outro@example.com"
    user.save()
    assert account_services.read_token(token) is None


def test_resend_is_throttled(client, login):
    user = make_user("ana@example.com", verified=False)
    login(user)
    url = reverse("accounts:resend-verification")
    client.post(url)
    assert len(mail.outbox) == 1
    client.post(url)  # dentro do intervalo: não reenvia
    assert len(mail.outbox) == 1
    user.refresh_from_db()
    user.verification_sent_at = timezone.now() - timedelta(minutes=5)
    user.save()
    client.post(url)
    assert len(mail.outbox) == 2


def test_unverified_user_cannot_create_table_or_join(client, login):
    user = make_user("ana@example.com", verified=False)
    login(user)
    pending = reverse("accounts:verification-pending")
    resp = client.post(reverse("tables:create"), {"name": "Minha mesa"})
    assert resp.status_code == 302 and resp.url == pending
    resp = client.get(reverse("tables:join", args=["ABCD2345"]))
    assert resp.status_code == 302 and resp.url == pending


def test_password_reset_flow(client):
    make_user("ana@example.com")
    client.post(reverse("accounts:password-reset"), {"email": "ana@example.com"})
    assert len(mail.outbox) == 1
    link = re.search(r"https?://[^/\s]+(/\S+)", mail.outbox[0].body).group(1)
    resp = client.get(link, follow=True)  # o Django troca o token por um redirecionamento
    assert resp.status_code == 200
    resp = client.post(
        resp.request["PATH_INFO"],
        {"new_password1": "nova-senha-forte-987", "new_password2": "nova-senha-forte-987"},
    )
    assert resp.status_code == 302
    login_resp = client.post(
        reverse("accounts:login"), {"email": "ana@example.com", "password": "nova-senha-forte-987"}
    )
    assert login_resp.status_code == 302


def test_password_reset_unknown_email_does_not_leak(client):
    resp = client.post(reverse("accounts:password-reset"), {"email": "nao@existe.com"})
    assert resp.status_code == 302
    assert len(mail.outbox) == 0


# --- Falha do servidor de e-mail (SMTP mal configurado ou fora do ar) ----------------------------


@pytest.fixture
def smtp_down(monkeypatch):
    import socket

    def boom(*args, **kwargs):
        raise socket.gaierror(11003, "getaddrinfo failed")

    monkeypatch.setattr("apps.accounts.services.send_mail", boom)
    monkeypatch.setattr("django.core.mail.message.EmailMessage.send", boom)


def test_signup_survives_smtp_failure(client, smtp_down):
    resp = client.post(reverse("accounts:signup"), SIGNUP)
    assert resp.status_code == 302  # nada de erro 500
    user = get_user_model().objects.get(email="ana@example.com")
    assert user.email_verified is False and user.verification_sent_at is None
    assert "_auth_user_id" in client.session
    follow = client.get(resp.url)
    assert "não conseguimos enviar" in follow.content.decode()


def test_resend_survives_smtp_failure_and_does_not_start_cooldown(client, login, smtp_down):
    user = make_user("ana@example.com", verified=False)
    login(user)
    resp = client.post(reverse("accounts:resend-verification"), follow=True)
    assert resp.status_code == 200 and "Não foi possível enviar" in resp.content.decode()
    user.refresh_from_db()
    assert user.verification_sent_at is None  # falhou: pode tentar de novo na hora


def test_password_reset_survives_smtp_failure(client, smtp_down):
    make_user("ana@example.com")
    resp = client.post(reverse("accounts:password-reset"), {"email": "ana@example.com"})
    assert resp.status_code == 302  # mesma resposta de sucesso, sem 500


# --- Perfil (RF-006) ---------------------------------------------------------------------------


def test_profile_requires_login(client):
    resp = client.get(reverse("accounts:profile"))
    assert resp.status_code == 302
    assert "/entrar/" in resp["Location"]


def test_profile_renames_user(client):
    user = make_user("ana@example.com", "Ana")
    client.force_login(user)
    resp = client.post(
        reverse("accounts:profile"), {"form": "profile", "display_name": "  Aninha "}
    )
    assert resp.status_code == 302
    user.refresh_from_db()
    assert user.display_name == "Aninha"


def test_profile_rename_notifies_tables(client, monkeypatch):
    from apps.board import realtime
    from apps.tables import services as table_services

    user = make_user("ana@example.com", "Ana")
    table = table_services.create_table(user, "Mina")
    calls = []
    monkeypatch.setattr(realtime, "notify_members", lambda table_id, seq: calls.append(table_id))
    client.force_login(user)
    client.post(reverse("accounts:profile"), {"form": "profile", "display_name": "Aninha"})
    assert calls == [table.pk]


def test_password_change_requires_current_password(client):
    user = make_user("ana@example.com", "Ana")
    client.force_login(user)
    new = "Outra-senha-bem-forte-42"
    resp = client.post(
        reverse("accounts:profile"),
        {"form": "password", "old_password": "errada", "new_password1": new, "new_password2": new},
    )
    assert resp.status_code == 200
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


def test_password_change_keeps_session(client):
    user = make_user("ana@example.com", "Ana")
    client.force_login(user)
    new = "Outra-senha-bem-forte-42"
    resp = client.post(
        reverse("accounts:profile"),
        {"form": "password", "old_password": PASSWORD, "new_password1": new, "new_password2": new},
    )
    assert resp.status_code == 302
    user.refresh_from_db()
    assert user.check_password(new)
    assert client.get(reverse("accounts:profile")).status_code == 200  # continua logado
