"""Itens do mapa: criar, editar, mover, trocar imagem e excluir (RF-040 a RF-054).

Todas as funções devolvem (item, seq) e seguem o mesmo roteiro, dentro de uma transação:
trava a mesa -> carrega o alvo -> REAUTORIZA com o estado lido do banco -> confere versão
e limites -> grava -> incrementa `seq`. Na Fase 3 os consumers WebSocket chamam as mesmas funções.
"""

import math
import re
from decimal import ROUND_FLOOR, Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.db.models import Max

from apps.tables.models import TableMember

from .. import conditions as conditions_catalog
from .. import leases, permissions, realtime
from ..models import Asset, ItemControl, Map, MapItem
from . import areas
from .assets import PDF_TYPE
from .common import MAX_ITEMS_PER_MAP, bump_seq, get_active_map, lock_table
from .errors import BoardError

COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
TOKEN_SIZES = (1, 2, 3, 4)  # Médio, Grande, Enorme, Imenso
MAX_OBJECT_SIZE = Decimal("100")
MAX_MAP_SIDE = 100
EDITABLE_FIELDS = {
    "name", "x", "y", "w", "h", "rotation", "z", "asset_id", "color",
    "visible_to_players", "locked", "controller_ids",
}  # fmt: skip


# --- Validação de campos -----------------------------------------------------------------------


def _dec(value, label: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise BoardError("invalid_value", f"{label} inválido.")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise BoardError("invalid_value", f"{label} inválido.") from None
    if not number.is_finite():
        raise BoardError("invalid_value", f"{label} inválido.")
    return number.quantize(Decimal("0.01"))


def _clean_name(value) -> str:
    name = " ".join(str(value or "").split())
    if not 1 <= len(name) <= 60:
        raise BoardError("invalid_value", "O nome deve ter de 1 a 60 caracteres.")
    return name


def _clean_color(value) -> str:
    value = (value or "").strip()
    if value and not COLOR_RE.match(value):
        raise BoardError("invalid_value", "Cor inválida. Use o formato #RRGGBB.")
    return value.lower()


def _clean_rotation(value) -> int:
    """Graus inteiros, 0 a 359 (giro livre). 360 e negativos são normalizados."""
    if isinstance(value, bool) or value is None:
        raise BoardError("invalid_value", "Rotação inválida.")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise BoardError("invalid_value", "Rotação inválida.") from None
    if not math.isfinite(number):
        raise BoardError("invalid_value", "Rotação inválida.")
    return round(number) % 360


def _is_integer(value: Decimal) -> bool:
    return value == value.to_integral_value()


def visual_box(item: MapItem) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Caixa envolvente que o item ocupa de fato (esquerda, topo, largura, altura): o item gira
    em torno do centro, então a caixa cresce conforme o ângulo."""
    rad = math.radians(item.rotation)
    cos, sin = abs(math.cos(rad)), abs(math.sin(rad))
    width = Decimal(str(round(float(item.w) * cos + float(item.h) * sin, 4)))
    height = Decimal(str(round(float(item.w) * sin + float(item.h) * cos, 4)))
    left = item.x + (item.w - width) / 2
    top = item.y + (item.h - height) / 2
    return left, top, width, height


def _validate_geometry(item: MapItem, active_map: Map, *, free: bool) -> None:
    """Tamanho por tipo e limites do mapa. `free`: posição fracionária permitida (mestre)."""
    if item.kind == MapItem.Kind.TOKEN:
        if item.w != item.h or not _is_integer(item.w) or int(item.w) not in TOKEN_SIZES:
            raise BoardError(
                "invalid_size", "Token deve ser quadrado, com 1, 2, 3 ou 4 quadrados de lado."
            )
    else:
        if not (0 < item.w <= MAX_OBJECT_SIZE and 0 < item.h <= MAX_OBJECT_SIZE):
            raise BoardError("invalid_size", "Tamanho inválido (até 100 quadrados por lado).")
    left, top, width, height = visual_box(item)
    eps = Decimal("0.005")  # tolerância de arredondamento da trigonometria
    if (
        left < -eps
        or top < -eps
        or left + width > active_map.cols + eps
        or top + height > active_map.rows + eps
    ):
        raise BoardError("out_of_bounds", "O item ficaria fora do mapa.")


def _get_asset(member: TableMember, asset_id) -> Asset:
    try:
        asset = Asset.objects.get(pk=asset_id, table_id=member.table_id)
    except (Asset.DoesNotExist, ValueError, TypeError):
        raise BoardError("not_found", "Imagem não encontrada.") from None
    if not permissions.can_view_asset(member, asset):
        raise BoardError("not_found", "Imagem não encontrada.")
    return asset


def _check_asset_kind(item: MapItem) -> None:
    """PDF não é imagem: só serve para segredos (abre no visualizador, não vai ao mapa)."""
    if item.asset and item.asset.content_type == PDF_TYPE and item.kind != MapItem.Kind.SECRET:
        raise BoardError("invalid_value", "PDF só pode ser usado em segredos do mestre.")


def _set_controllers(item: MapItem, member: TableMember, ids) -> None:
    if item.kind == MapItem.Kind.MAP_IMAGE and ids:
        raise BoardError("invalid_value", "Imagens de mapa não têm controladores.")
    ids = {str(i) for i in (ids or [])}
    valid = {
        str(pk)
        for pk in TableMember.objects.filter(
            table_id=member.table_id,
            pk__in=ids,
            role=TableMember.Role.PLAYER,
            status=TableMember.Status.ACTIVE,
        ).values_list("pk", flat=True)
    }
    if valid != ids:
        raise BoardError("invalid_value", "Controlador inválido.")
    item.controls.exclude(member_id__in=valid).delete()
    existing = {str(i) for i in item.controls.values_list("member_id", flat=True)}
    ItemControl.objects.bulk_create(ItemControl(item=item, member_id=pk) for pk in valid - existing)


# --- Carga e autorização -----------------------------------------------------------------------


def _load(member: TableMember, item_id) -> MapItem:
    """Item do mapa ATIVO desta mesa, travado. Item invisível ao jogador = não encontrado."""
    try:
        item = (
            MapItem.objects.select_for_update(of=("self",))
            .select_related("map", "asset")
            .get(pk=item_id, map__table_id=member.table_id, map__is_active=True)
        )
    except (MapItem.DoesNotExist, ValueError):
        raise BoardError("not_found", "Item não encontrado.") from None
    if not permissions.can_view_item(member, item):
        raise BoardError("not_found", "Item não encontrado.")
    return item


def _check_version(item: MapItem, member: TableMember, base_version) -> None:
    if base_version != item.version:
        from .snapshot import serialize_item

        raise BoardError(
            "stale_version",
            "O item mudou enquanto você mexia nele.",
            detail={"current": serialize_item(item, member)},
        )


def _check_lease(item: MapItem, member: TableMember) -> None:
    """Outro participante está arrastando o item (C1). O mestre passa por cima (C2)."""
    if member.is_dm:
        return
    holder = leases.holder(member.table_id, item.pk)
    if holder is None or holder == str(member.pk):
        return
    other = TableMember.objects.select_related("user").filter(pk=holder).first()
    name = other.user.display_name if other else "Outra pessoa"
    raise BoardError(
        "item_locked", f"{name} está movendo este item.", detail={"by": holder, "by_name": name}
    )


def _require_dm(member: TableMember) -> None:
    if not permissions.can_manage_board(member):
        raise BoardError("forbidden", "Apenas o mestre pode fazer isto.")


def _save(item: MapItem, member: TableMember) -> tuple[MapItem, int]:
    item.version += 1
    item.save()
    seq = bump_seq(member.table_id)
    realtime.notify_item(member.table_id, item.pk, seq)
    return item, seq


def _fit_map_image(item: MapItem, active_map: Map) -> None:
    """Imagem de mapa solta no tabuleiro: o MAPA cresce para caber a imagem no tamanho dela.

    Se a imagem for maior que o limite do mapa (100 quadrados), ela é reduzida (mantendo a
    proporção) em vez de falhar. Nunca encolhe o mapa.
    """
    biggest = max(item.w, item.h)
    if biggest > MAX_MAP_SIDE:
        factor = Decimal(MAX_MAP_SIDE) / biggest
        item.w = (item.w * factor).quantize(Decimal("0.01"), rounding=ROUND_FLOOR)
        item.h = (item.h * factor).quantize(Decimal("0.01"), rounding=ROUND_FLOOR)
    left, top, width, height = visual_box(item)
    if left < 0:  # girou e passou da borda: empurra para dentro
        item.x -= left
    if top < 0:
        item.y -= top
    left, top, width, height = visual_box(item)
    need_cols = min(MAX_MAP_SIDE, math.ceil(left + width - Decimal("0.005")))
    need_rows = min(MAX_MAP_SIDE, math.ceil(top + height - Decimal("0.005")))
    if need_cols > active_map.cols or need_rows > active_map.rows:
        active_map.cols = max(active_map.cols, need_cols)
        active_map.rows = max(active_map.rows, need_rows)
        active_map.save(update_fields=["cols", "rows"])


# --- Operações ---------------------------------------------------------------------------------


@transaction.atomic
def create_item(member: TableMember, data: dict) -> tuple[MapItem, int]:
    _require_dm(member)
    lock_table(member.table_id)
    active_map = get_active_map(member.table_id)
    if active_map.items.count() >= MAX_ITEMS_PER_MAP:
        raise BoardError("limit_reached", f"Limite de {MAX_ITEMS_PER_MAP} itens por mapa.")

    kind = data.get("kind")
    if kind not in MapItem.Kind.values:
        raise BoardError("invalid_value", "Tipo de item inválido.")
    w = _dec(data.get("w", 1), "Largura")
    h = _dec(data.get("h", w if kind == MapItem.Kind.TOKEN else 1), "Altura")
    item = MapItem(
        map=active_map,
        kind=kind,
        name=_clean_name(data.get("name")),
        x=_dec(data.get("x", 0), "x"),
        y=_dec(data.get("y", 0), "y"),
        w=w,
        h=h,
        rotation=_clean_rotation(data.get("rotation", 0)),
        color=_clean_color(data.get("color")),
        visible_to_players=bool(data.get("visible_to_players", True)),
        locked=bool(data.get("locked", False)),
    )
    if data.get("asset_id"):
        item.asset = _get_asset(member, data["asset_id"])
    if kind == MapItem.Kind.MAP_IMAGE and item.asset is None:
        raise BoardError("invalid_value", "Imagem de mapa precisa de uma imagem.")
    if kind == MapItem.Kind.SECRET and item.asset is None:
        raise BoardError("invalid_value", "Segredo precisa de uma imagem.")
    _check_asset_kind(item)
    if "z" in data:
        item.z = int(data["z"])
    else:
        top = MapItem.objects.filter(map=active_map, kind=kind).aggregate(m=Max("z"))["m"]
        item.z = 0 if top is None else top + 1
    if kind == MapItem.Kind.MAP_IMAGE and data.get("expand_map"):
        _fit_map_image(item, active_map)
    _validate_geometry(item, active_map, free=True)
    item.save()
    _set_controllers(item, member, data.get("controller_ids"))
    seq = bump_seq(member.table_id)
    realtime.notify_item(member.table_id, item.pk, seq)
    return item, seq


def _apply_geometry(item: MapItem, changes: dict) -> None:
    for field in ("x", "y", "w", "h"):
        if field in changes:
            setattr(item, field, _dec(changes[field], field))
    if item.kind == MapItem.Kind.TOKEN and ("w" in changes) != ("h" in changes):
        # Token é sempre quadrado: aceita só um dos lados e copia para o outro.
        if "w" in changes:
            item.h = item.w
        else:
            item.w = item.h
    if "rotation" in changes:
        item.rotation = _clean_rotation(changes["rotation"])
    if "z" in changes:
        try:
            item.z = int(changes["z"])
        except (TypeError, ValueError):
            raise BoardError("invalid_value", "Camada inválida.") from None


ADJUSTABLE_FIELDS = {"x", "y", "w", "h", "rotation", "z", "locked"}


@transaction.atomic
def adjust_item(member: TableMember, item_id, base_version, changes: dict) -> tuple[MapItem, int]:
    """Ajustes que qualquer participante pode fazer (posição, tamanho, giro, camada, trava)."""
    lock_table(member.table_id)
    item = _load(member, item_id)
    if not permissions.can_adjust_item(member, item):
        raise BoardError("forbidden", "Você não pode alterar este item.")
    changes = dict(changes)
    expand_map = bool(changes.pop("expand_map", False))
    unknown = set(changes) - ADJUSTABLE_FIELDS
    if unknown:
        raise BoardError("invalid_value", f"Campo não ajustável: {', '.join(sorted(unknown))}.")
    if not changes:
        raise BoardError("invalid_value", "Nada para alterar.")
    # Item travado: só dá para destravar (trava é do mestre, mas qualquer um solta)
    if not member.is_dm and item.locked and set(changes) != {"locked"}:
        raise BoardError("forbidden", "Item travado. Destrave-o primeiro.")
    _check_version(item, member, base_version)
    _apply_geometry(item, changes)
    if "locked" in changes:
        item.locked = bool(changes["locked"])
    if expand_map and item.kind == MapItem.Kind.MAP_IMAGE:
        _fit_map_image(item, item.map)
    _validate_geometry(item, item.map, free=True)
    return _save(item, member)


@transaction.atomic
def update_item(member: TableMember, item_id, base_version, changes: dict) -> tuple[MapItem, int]:
    _require_dm(member)
    lock_table(member.table_id)
    item = _load(member, item_id)
    _check_version(item, member, base_version)
    changes = dict(changes)
    if changes == {"kind": MapItem.Kind.MAP_IMAGE}:
        if not item.asset_id or item.kind == MapItem.Kind.MAP_IMAGE:
            raise BoardError("invalid_value", "Selecione um personagem ou objeto com imagem.")
        asset = item.asset
        item.kind = MapItem.Kind.MAP_IMAGE
        _check_asset_kind(item)
        scale = max(
            Decimal(settings.BOARD_PX_PER_SQUARE),
            Decimal(max(asset.width_px, asset.height_px)) / MAX_MAP_SIDE,
        )
        unit = Decimal("0.01")
        item.w = max(unit, (asset.width_px / scale).quantize(unit))
        item.h = max(unit, (asset.height_px / scale).quantize(unit))
        item.kind = MapItem.Kind.MAP_IMAGE
        item.x = item.y = Decimal(0)
        item.rotation = 0
        item.conditions = []
        item.controls.all().delete()
        item.cast_areas.update(caster_token=None)
        areas.forget_token(item.map_id, item.pk)
        _fit_map_image(item, item.map)
        _validate_geometry(item, item.map, free=True)
        return _save(item, member)
    expand_map = bool(changes.pop("expand_map", False))
    unknown = set(changes) - EDITABLE_FIELDS
    if unknown:
        raise BoardError("invalid_value", f"Campo não editável: {', '.join(sorted(unknown))}.")

    if "name" in changes:
        item.name = _clean_name(changes["name"])
    _apply_geometry(item, changes)
    if "color" in changes:
        item.color = _clean_color(changes["color"])
    if "visible_to_players" in changes:
        item.visible_to_players = bool(changes["visible_to_players"])
    if "locked" in changes:
        item.locked = bool(changes["locked"])
    if "asset_id" in changes:
        item.asset = _get_asset(member, changes["asset_id"]) if changes["asset_id"] else None
        if item.kind == MapItem.Kind.MAP_IMAGE and item.asset is None:
            raise BoardError("invalid_value", "Imagem de mapa precisa de uma imagem.")
        if item.kind == MapItem.Kind.SECRET and item.asset is None:
            raise BoardError("invalid_value", "Segredo precisa de uma imagem.")
        _check_asset_kind(item)
    if expand_map and item.kind == MapItem.Kind.MAP_IMAGE:
        _fit_map_image(item, item.map)
    _validate_geometry(item, item.map, free=True)
    if "controller_ids" in changes:
        _set_controllers(item, member, changes["controller_ids"])
    return _save(item, member)


@transaction.atomic
def move_item(member: TableMember, item_id, x, y, base_version) -> tuple[MapItem, int]:
    lock_table(member.table_id)
    item = _load(member, item_id)
    # Reautoriza com o estado do banco: revogação de controle ou trava valem na hora (C4).
    if not permissions.can_move_item(member, item):
        raise BoardError("forbidden", "Você não pode mover este item.")
    _check_lease(item, member)
    _check_version(item, member, base_version)
    item.x, item.y = _dec(x, "x"), _dec(y, "y")
    _validate_geometry(item, item.map, free=member.is_dm)
    table_id, item_pk, member_pk = member.table_id, item.pk, member.pk
    # Movimento confirmado encerra o arrasto. O do mestre encerra o de qualquer um (C2).
    if member.is_dm:
        transaction.on_commit(lambda: leases.clear(table_id, item_pk))
    else:
        transaction.on_commit(lambda: leases.release(table_id, item_pk, member_pk))
    return _save(item, member)


@transaction.atomic
def set_item_image(member: TableMember, item_id, asset_id, base_version) -> tuple[MapItem, int]:
    lock_table(member.table_id)
    item = _load(member, item_id)
    if not permissions.can_set_item_image(member, item):
        raise BoardError("forbidden", "Você não pode trocar a imagem deste item.")
    _check_version(item, member, base_version)
    item.asset = _get_asset(member, asset_id)
    _check_asset_kind(item)
    return _save(item, member)


@transaction.atomic
def set_item_conditions(
    member: TableMember, item_id, conditions, base_version
) -> tuple[MapItem, int]:
    """Substitui a lista de condições do token (mestre, ou jogador no token que controla)."""
    lock_table(member.table_id)
    item = _load(member, item_id)
    if not permissions.can_set_conditions(member, item):
        raise BoardError("forbidden", "Você não pode alterar as condições deste item.")
    try:
        cleaned = conditions_catalog.clean_conditions(conditions)
    except ValueError as exc:
        raise BoardError("invalid_value", str(exc)) from None
    _check_version(item, member, base_version)
    item.conditions = cleaned
    return _save(item, member)


@transaction.atomic
def delete_item(member: TableMember, item_id) -> int:
    _require_dm(member)
    lock_table(member.table_id)
    item = _load(member, item_id)
    item_pk, map_id = item.pk, item.map_id
    item.delete()  # o lançador das áreas vira nulo (SET_NULL); a área continua do criador
    areas.forget_token(map_id, item_pk)
    seq = bump_seq(member.table_id)
    realtime.notify_removed(member.table_id, item_pk, seq)
    return seq


def _copy_name(name: str) -> str:
    """'Orc' -> 'Orc 2', 'Orc 2' -> 'Orc 3' (cabe em 60 caracteres)."""
    match = re.fullmatch(r"(.*?)\s(\d+)", name)
    base, n = (match.group(1), int(match.group(2)) + 1) if match else (name, 2)
    suffix = f" {n}"
    return base[: 60 - len(suffix)] + suffix


@transaction.atomic
def duplicate_item(member: TableMember, item_id) -> tuple[MapItem, int]:
    """Cópia do item (RF-049): sem controladores, deslocada 1 quadrado, por cima do original."""
    _require_dm(member)
    lock_table(member.table_id)
    source = _load(member, item_id)
    active_map = source.map
    if active_map.items.count() >= MAX_ITEMS_PER_MAP:
        raise BoardError("limit_reached", f"Limite de {MAX_ITEMS_PER_MAP} itens por mapa.")
    top = MapItem.objects.filter(map=active_map, kind=source.kind).aggregate(m=Max("z"))["m"]
    copy = MapItem(
        map=active_map,
        kind=source.kind,
        name=_copy_name(source.name),
        w=source.w,
        h=source.h,
        rotation=source.rotation,
        color=source.color,
        asset=source.asset,
        visible_to_players=source.visible_to_players,
        locked=source.locked,
        z=(top or 0) + 1,
    )
    # 1 quadrado à direita; se não couber, abaixo, à esquerda, acima
    for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1), (1, 1), (-1, -1)):
        copy.x, copy.y = source.x + dx, source.y + dy
        try:
            _validate_geometry(copy, active_map, free=True)
            break
        except BoardError:
            continue
    else:
        raise BoardError("out_of_bounds", "Não há espaço ao lado do item para a cópia.")
    copy.save()
    seq = bump_seq(member.table_id)
    realtime.notify_item(member.table_id, copy.pk, seq)
    return copy, seq
