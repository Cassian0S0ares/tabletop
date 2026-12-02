"""Mapas da mesa (RF-030 a RF-033). Só o mestre gerencia."""

from django.db import transaction
from django.db.models import F, Q

from apps.tables.models import TableMember

from .. import permissions, realtime
from ..models import AreaEffect, Map, MapItem
from .common import MAX_MAPS_PER_TABLE, bump_seq, lock_table
from .errors import BoardError

DEFAULT_COLS, DEFAULT_ROWS = 20, 15


def _require_dm(member: TableMember) -> None:
    if not permissions.can_manage_board(member):
        raise BoardError("forbidden", "Apenas o mestre gerencia os mapas.")


def _clean_name(name) -> str:
    name = " ".join(str(name or "").split())
    if not 1 <= len(name) <= 60:
        raise BoardError("invalid_value", "O nome do mapa deve ter de 1 a 60 caracteres.")
    return name


def _clean_dim(value, label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise BoardError("invalid_size", f"{label} deve ser um número inteiro.") from None
    if not 1 <= number <= 100:
        raise BoardError("invalid_size", f"{label} deve ficar entre 1 e 100 quadrados.")
    return number


def create_initial_map(table) -> Map:
    """Mapa vazio e ativo criado junto com a mesa (RF-010)."""
    return Map.objects.create(
        table=table, name="Mapa 1", cols=DEFAULT_COLS, rows=DEFAULT_ROWS, is_active=True
    )


@transaction.atomic
def create_map(member: TableMember, name, cols=DEFAULT_COLS, rows=DEFAULT_ROWS) -> tuple[Map, int]:
    _require_dm(member)
    lock_table(member.table_id)
    if Map.objects.filter(table_id=member.table_id).count() >= MAX_MAPS_PER_TABLE:
        raise BoardError("limit_reached", f"Limite de {MAX_MAPS_PER_TABLE} mapas por mesa.")
    new_map = Map.objects.create(
        table_id=member.table_id,
        name=_clean_name(name),
        cols=_clean_dim(cols, "Colunas"),
        rows=_clean_dim(rows, "Linhas"),
    )
    seq = bump_seq(member.table_id)
    realtime.notify_reload(member.table_id, seq)
    return new_map, seq


def _get_map(member: TableMember, map_id) -> Map:
    try:
        return Map.objects.select_for_update().get(pk=map_id, table_id=member.table_id)
    except Map.DoesNotExist:
        raise BoardError("not_found", "Mapa não encontrado.") from None


@transaction.atomic
def update_map(member: TableMember, map_id, *, name=None, cols=None, rows=None) -> tuple[Map, int]:
    _require_dm(member)
    lock_table(member.table_id)
    target = _get_map(member, map_id)
    if name is not None:
        target.name = _clean_name(name)
    if cols is not None:
        target.cols = _clean_dim(cols, "Colunas")
    if rows is not None:
        target.rows = _clean_dim(rows, "Linhas")
    # Não deixa encolher o mapa por cima de itens já posicionados.
    overflow = MapItem.objects.filter(map=target).filter(
        Q(x__gt=target.cols - F("w")) | Q(y__gt=target.rows - F("h"))
    )
    if overflow.exists():
        raise BoardError(
            "invalid_size", "Há itens fora do novo tamanho. Mova-os antes de reduzir o mapa."
        )
    target.save()
    seq = bump_seq(member.table_id)
    realtime.notify_reload(member.table_id, seq)
    return target, seq


@transaction.atomic
def activate_map(member: TableMember, map_id) -> tuple[Map, int]:
    _require_dm(member)
    lock_table(member.table_id)
    target = _get_map(member, map_id)
    if not target.is_active:
        # Desativa o anterior antes de ativar o novo (índice único parcial).
        Map.objects.filter(table_id=member.table_id, is_active=True).update(is_active=False)
        target.is_active = True
        target.save(update_fields=["is_active"])
        # As áreas do mapa anterior saem (reason "map_changed"): o snapshot novo já não as tem.
        AreaEffect.objects.filter(map__table_id=member.table_id).exclude(map=target).delete()
    seq = bump_seq(member.table_id)
    realtime.notify_reload(member.table_id, seq)
    return target, seq


@transaction.atomic
def delete_map(member: TableMember, map_id) -> int:
    _require_dm(member)
    lock_table(member.table_id)
    target = _get_map(member, map_id)
    if target.is_active:
        raise BoardError("in_use", "Ative outro mapa antes de excluir o mapa ativo.")
    target.delete()  # itens saem em cascata; as imagens continuam na biblioteca
    seq = bump_seq(member.table_id)
    realtime.notify_reload(member.table_id, seq)
    return seq
