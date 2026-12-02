"""Regras de negócio de mesas, convites e participantes.

Toda autorização acontece aqui (e não só nas views/templates), de modo que o mesmo código
serve às views HTTP e, na Fase 3, aos consumers WebSocket.
"""

import secrets
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Invite, Table, TableMember

# Sem 0/O/1/I/L, para não confundir ao ditar o código.
INVITE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
INVITE_CODE_LENGTH = 8


class JoinError(Exception):
    """Falha ao entrar na mesa. `code` é estável (usado em testes e mensagens)."""

    MESSAGES = {
        "invalid": "Convite inválido.",
        "expired": "Este convite expirou.",
        "revoked": "Este convite foi revogado.",
        "exhausted": "Este convite já atingiu o limite de usos.",
        "full": "A mesa está cheia.",
        "banned": "Você não pode entrar nesta mesa.",
    }

    def __init__(self, code: str):
        self.code = code
        super().__init__(self.MESSAGES[code])


def _members_changed(table_id) -> None:
    """Avisa as conexões da mesa (com `seq`): a lista muda e quem perdeu o acesso é desligado."""
    from apps.board import realtime
    from apps.board.services.common import bump_seq

    realtime.notify_members(table_id, bump_seq(table_id))


def normalize_code(raw: str) -> str:
    return "".join(raw.split()).upper()


def generate_code() -> str:
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_CODE_LENGTH))


# --- Consultas / autorização -------------------------------------------------------------


def get_active_member(user, table_id) -> TableMember | None:
    """Vínculo ativo do usuário com a mesa, ou None. Base de toda a autorização."""
    return (
        TableMember.objects.select_related("table", "user")
        .filter(table_id=table_id, user=user, status=TableMember.Status.ACTIVE)
        .first()
    )


def require_dm(member: TableMember | None) -> TableMember:
    if member is None or not member.is_active or not member.is_dm:
        raise PermissionDenied("Apenas o mestre pode fazer isto.")
    return member


def active_player_count(table: Table) -> int:
    return table.members.filter(
        role=TableMember.Role.PLAYER, status=TableMember.Status.ACTIVE
    ).count()


# --- Mesas ---------------------------------------------------------------------------------


@transaction.atomic
def create_table(user, name: str) -> Table:
    table = Table.objects.create(
        name=name.strip(), owner=user, max_players=settings.TABLE_MAX_PLAYERS
    )
    TableMember.objects.create(table=table, user=user, role=TableMember.Role.DM)
    from apps.board.services.maps import create_initial_map

    create_initial_map(table)
    return table


def rename_table(member: TableMember, name: str) -> Table:
    require_dm(member)
    table = member.table
    table.name = name.strip()
    table.save(update_fields=["name", "updated_at"])
    return table


def delete_table(member: TableMember, confirmation: str) -> None:
    require_dm(member)
    if confirmation.strip() != member.table.name:
        raise ValueError("A confirmação não confere com o nome da mesa.")
    from apps.board import realtime
    from apps.board.services.assets import purge_table_files

    table = member.table
    table_id = table.pk
    purge_table_files(table)
    table.delete()
    realtime.notify_closed(table_id)  # as conexões recebem table.closed e são fechadas


# --- Convites ------------------------------------------------------------------------------


def active_invite(table: Table) -> Invite | None:
    for invite in table.invites.filter(revoked_at__isnull=True).order_by("-created_at"):
        if invite.is_usable():
            return invite
    return None


@transaction.atomic
def create_invite(
    member: TableMember, *, validity_days: int | None = None, max_uses=None
) -> Invite:
    """Gera um novo convite e revoga os anteriores (um convite ativo por mesa)."""
    require_dm(member)
    now = timezone.now()
    member.table.invites.filter(revoked_at__isnull=True).update(revoked_at=now)
    days = settings.INVITE_DEFAULT_VALIDITY_DAYS if validity_days is None else validity_days
    expires_at = now + timedelta(days=days) if days else None
    for _ in range(10):
        try:
            with transaction.atomic():
                return Invite.objects.create(
                    table=member.table,
                    code=generate_code(),
                    created_by=member,
                    expires_at=expires_at,
                    max_uses=max_uses,
                )
        except IntegrityError:  # colisão de código: tenta outro
            continue
    raise RuntimeError("Não foi possível gerar um código de convite único.")


def revoke_invite(member: TableMember) -> int:
    require_dm(member)
    return member.table.invites.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())


def find_invite(raw_code: str) -> Invite | None:
    return (
        Invite.objects.select_related("table", "table__owner")
        .filter(code=normalize_code(raw_code))
        .first()
    )


def invite_problem(invite: Invite | None) -> str | None:
    """Código do problema do convite (para exibir antes de confirmar), ou None se utilizável."""
    if invite is None:
        return "invalid"
    if invite.revoked_at is not None:
        return "revoked"
    if invite.expires_at is not None and timezone.now() >= invite.expires_at:
        return "expired"
    if invite.max_uses is not None and invite.uses >= invite.max_uses:
        return "exhausted"
    return None


@transaction.atomic
def join_with_code(user, raw_code: str) -> tuple[TableMember, bool]:
    """Entra na mesa por convite. Devolve (vínculo, criado_agora).

    Trava a linha da mesa antes de contar jogadores: duas entradas simultâneas para a última
    vaga são serializadas e só uma vence (RF-014).
    """
    invite = find_invite(raw_code)
    if invite is None:
        raise JoinError("invalid")
    table = Table.objects.select_for_update().get(pk=invite.table_id)
    invite = Invite.objects.select_for_update().get(pk=invite.pk)

    existing = TableMember.objects.filter(table=table, user=user).first()
    if existing is not None:
        if existing.status == TableMember.Status.BANNED:
            raise JoinError("banned")
        if existing.status == TableMember.Status.ACTIVE:
            return existing, False  # já participa: sem duplicar nem consumir o convite

    problem = invite_problem(invite)
    if problem:
        raise JoinError(problem)
    if active_player_count(table) >= table.max_players:
        raise JoinError("full")

    if existing is not None:  # estava removido: reativa
        existing.status = TableMember.Status.ACTIVE
        existing.joined_at = timezone.now()
        existing.save(update_fields=["status", "joined_at"])
        member = existing
    else:
        member = TableMember.objects.create(table=table, user=user, role=TableMember.Role.PLAYER)
    invite.uses += 1
    invite.save(update_fields=["uses"])
    _members_changed(table.pk)
    return member, True


# --- Participantes -------------------------------------------------------------------------


def _target_member(actor: TableMember, target_id) -> TableMember:
    """Alvo dentro da MESMA mesa do ator; qualquer outro caso é 'não encontrado'."""
    try:
        target = TableMember.objects.select_related("user").get(pk=target_id, table=actor.table)
    except TableMember.DoesNotExist:
        raise TableMember.DoesNotExist("Participante não encontrado.") from None
    if target.is_dm:
        raise PermissionDenied("O mestre não pode ser removido nem banido.")
    return target


@transaction.atomic
def remove_member(actor: TableMember, target_id) -> TableMember:
    require_dm(actor)
    target = _target_member(actor, target_id)
    if target.status == TableMember.Status.ACTIVE:
        target.status = TableMember.Status.REMOVED
        target.save(update_fields=["status"])
        target.controls.all().delete()  # perde o controle dos tokens (RF-025)
        _members_changed(target.table_id)  # fecha as conexões dele (4403)
    return target


@transaction.atomic
def ban_member(actor: TableMember, target_id) -> TableMember:
    require_dm(actor)
    target = _target_member(actor, target_id)
    target.status = TableMember.Status.BANNED
    target.save(update_fields=["status"])
    target.controls.all().delete()
    _members_changed(target.table_id)
    return target


@transaction.atomic
def unban_member(actor: TableMember, target_id) -> TableMember:
    """Desfaz o banimento: o usuário volta ao estado 'removido' (precisa de convite para entrar)."""
    require_dm(actor)
    target = _target_member(actor, target_id)
    if target.status == TableMember.Status.BANNED:
        target.status = TableMember.Status.REMOVED
        target.save(update_fields=["status"])
    return target


@transaction.atomic
def leave_table(member: TableMember) -> None:
    if member.is_dm:
        raise PermissionDenied("O mestre não pode sair; encerre a mesa.")
    member.status = TableMember.Status.REMOVED
    member.save(update_fields=["status"])
    member.controls.all().delete()  # tokens ficam sem controlador (RF-027)
    _members_changed(member.table_id)


def touch_access(member: TableMember) -> None:
    TableMember.objects.filter(pk=member.pk).update(last_accessed_at=timezone.now())
