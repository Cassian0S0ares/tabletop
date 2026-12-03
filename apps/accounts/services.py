"""Verificação de e-mail: token assinado, com expiração, sem guardar nada extra no banco."""

import logging
import smtplib
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)
SALT = "accounts.email-verification"


class EmailDeliveryError(Exception):
    """O servidor de e-mail recusou ou não foi alcançado (configuração SMTP, rede etc.)."""


class ResendTooSoon(Exception):
    def __init__(self, wait_seconds: int):
        self.wait_seconds = wait_seconds
        super().__init__(f"Aguarde {wait_seconds}s para reenviar.")


def make_token(user) -> str:
    return signing.dumps({"uid": user.pk, "email": user.email}, salt=SALT)


def read_token(token: str):
    """Devolve o usuário do token, ou None se inválido/expirado/e-mail alterado."""
    from django.contrib.auth import get_user_model

    try:
        data = signing.loads(token, salt=SALT, max_age=settings.EMAIL_VERIFICATION_MAX_AGE)
    except signing.BadSignature:  # inclui SignatureExpired
        return None
    User = get_user_model()
    try:
        user = User.objects.get(pk=data["uid"])
    except User.DoesNotExist:
        return None
    return user if user.email == data["email"] else None


def send_verification_email(user, request, *, enforce_interval: bool = False) -> None:
    now = timezone.now()
    if enforce_interval and user.verification_sent_at:
        elapsed = (now - user.verification_sent_at).total_seconds()
        interval = settings.EMAIL_VERIFICATION_RESEND_INTERVAL
        if elapsed < interval:
            raise ResendTooSoon(int(interval - elapsed) + 1)
    url = request.build_absolute_uri(
        reverse("accounts:verify-email", kwargs={"token": make_token(user)})
    )
    body = render_to_string("accounts/email_verification.txt", {"user": user, "url": url})
    try:
        send_mail("Confirme seu e-mail — Tabletop", body, None, [user.email])
    except (OSError, smtplib.SMTPException) as exc:
        logger.exception("Falha ao enviar o e-mail de verificação (usuário %s)", user.pk)
        raise EmailDeliveryError from exc
    user.verification_sent_at = now
    user.save(update_fields=["verification_sent_at"])


def mark_verified(user) -> None:
    if not user.email_verified:
        user.email_verified = True
        user.save(update_fields=["email_verified"])


def verification_expires_in() -> timedelta:
    return timedelta(seconds=settings.EMAIL_VERIFICATION_MAX_AGE)


def rename_user(user, display_name: str) -> None:
    """Troca o nome de exibição (RF-006) e avisa as mesas abertas, que mostram o nome novo."""
    from django.db import transaction

    from apps.tables.models import TableMember
    from apps.tables.services import _members_changed

    with transaction.atomic():
        user.display_name = display_name
        user.save(update_fields=["display_name"])
        table_ids = TableMember.objects.filter(
            user=user, status=TableMember.Status.ACTIVE
        ).values_list("table_id", flat=True)
        for table_id in table_ids:
            _members_changed(table_id)
