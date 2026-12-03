"""Áreas de efeito: criar, posicionar, confirmar, recalcular, remover e expirar (§3.7, RF-060–068).

O servidor é a única fonte do cálculo de atingidos (RF-068). Mesmo roteiro dos itens: transação,
trava da mesa, reautorização com o estado do banco, versão, `seq` e aviso após o commit.

O posicionamento em `preview` é rápido e efêmero (até 15/s): não incrementa `seq` nem `version`
(§7.3.1). Ele é calculado em `preview_payload` e gravado de vez em quando com `persist_preview`.
"""

from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.tables.models import TableMember

from .. import permissions, realtime
from ..geometry import COVER_MODES, SHAPES, Shape, token_hit
from ..models import AreaEffect, Map, MapItem
from .common import bump_seq, lock_table
from .errors import BoardError

# Paleta fixa de 8 cores (RF-066), legíveis sobre o fundo escuro do mapa.
PALETTE = ("#e5484d", "#f76b15", "#ffc53d", "#46a758", "#12a594", "#0090ff", "#8e4ec6", "#d6409f")
DEFAULT_COLOR = "#f76b15"
TTL_CHOICES = (30, 120, 600, None)  # None = "até remover"
MAX_AREAS_PER_MAP = 20
MAX_AREAS_PER_PLAYER = 2
MAX_PREVIEWS_PER_PLAYER = 1
PREVIEW_ABANDON = timedelta(seconds=30)
MAX_DIMENSION = 60
GEOMETRY_FIELDS = ("shape", "origin", "direction_deg", "size", "width", "height", "cover_mode")
EDITABLE = {*GEOMETRY_FIELDS, "label", "color"}


# --- Validação -----------------------------------------------------------------------------------


def _int(value, label, low, high, code="invalid_size") -> int:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise BoardError(code, f"{label} inválido.")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise BoardError(code, f"{label} inválido.") from None
    if not number.is_finite() or number != number.to_integral_value():
        raise BoardError(code, f"{label} deve ser um número inteiro de quadrados.")
    if not low <= number <= high:
        raise BoardError(code, f"{label} deve ficar entre {low} e {high}.")
    return int(number)


def _half(value, label) -> Decimal:
    """Coordenada da origem: múltiplo de 0,5 (vértice ou centro de quadrado)."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise BoardError("invalid_value", f"{label} inválido.")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise BoardError("invalid_value", f"{label} inválido.") from None
    if not number.is_finite() or (number * 2) != (number * 2).to_integral_value():
        raise BoardError(
            "invalid_value", "A origem deve ficar num vértice ou no centro de um quadrado."
        )
    return number.quantize(Decimal("0.1"))


def clean_params(data: dict, active_map: Map, base: dict | None = None) -> dict:
    """Valida e normaliza os parâmetros. `base`: valores atuais (para alterações parciais)."""
    params = dict(base or {})
    if "shape" in data:
        if data["shape"] not in SHAPES:
            raise BoardError("invalid_value", "Forma inválida.")
        params["shape"] = data["shape"]
    if "shape" not in params:
        raise BoardError("invalid_value", "Informe a forma.")
    shape = params["shape"]

    if "origin" in data:
        origin = data["origin"]
        if not isinstance(origin, dict):
            raise BoardError("invalid_value", "Origem inválida.")
        x, y = _half(origin.get("x"), "x"), _half(origin.get("y"), "y")
        if not (0 <= x <= active_map.cols and 0 <= y <= active_map.rows):
            raise BoardError("out_of_bounds", "A origem da área deve ficar dentro do mapa.")
        params["origin_x"], params["origin_y"] = x, y
    if "origin_x" not in params:
        raise BoardError("invalid_value", "Informe a origem.")

    if "direction_deg" in data:
        params["direction_deg"] = (
            _int(data["direction_deg"], "Direção", -360, 720, "invalid_value") % 360
        )
    params.setdefault("direction_deg", 0)
    if "size" in data:
        params["size"] = _int(data["size"], "Tamanho", 1, MAX_DIMENSION)
    if "size" not in params:
        raise BoardError("invalid_size", "Informe o tamanho.")

    if shape == "line":
        width = data.get("width", params.get("width")) or 1
        params["width"] = _int(width, "Largura", 1, MAX_DIMENSION)
    else:
        params["width"] = None
    if shape == "cylinder":
        height = data.get("height", params.get("height"))
        params["height"] = (
            None if height in (None, "") else _int(height, "Altura", 1, MAX_DIMENSION)
        )
    else:
        params["height"] = None

    if "label" in data:
        label = " ".join(str(data["label"] or "").split())
        if len(label) > 40:
            raise BoardError("invalid_value", "O rótulo pode ter até 40 caracteres.")
        params["label"] = label
    params.setdefault("label", "")
    if "color" in data:
        color = str(data["color"] or "").lower()
        if color not in PALETTE:
            raise BoardError("invalid_value", "Cor fora da paleta.")
        params["color"] = color
    params.setdefault("color", DEFAULT_COLOR)
    if "cover_mode" in data:
        if data["cover_mode"] not in COVER_MODES:
            raise BoardError("invalid_value", "Regra de atingido inválida.")
        params["cover_mode"] = data["cover_mode"]
    params.setdefault("cover_mode", "center")
    return params


def params_of(area: AreaEffect) -> dict:
    return {
        "shape": area.shape,
        "origin_x": area.origin_x,
        "origin_y": area.origin_y,
        "direction_deg": area.direction_deg,
        "size": area.size,
        "width": area.width,
        "height": area.height,
        "label": area.label,
        "color": area.color,
        "cover_mode": area.cover_mode,
    }


def shape_of(params: dict) -> Shape:
    return Shape(
        shape=params["shape"],
        ox=float(params["origin_x"]),
        oy=float(params["origin_y"]),
        direction_deg=params["direction_deg"],
        size=params["size"],
        width=params.get("width"),
    )


# --- Cálculo de atingidos ------------------------------------------------------------------------


def map_tokens(map_id) -> list[tuple[str, float, float, int, bool]]:
    """Tokens do mapa como (id, x, y, lado, visível). Ocultos entram no cálculo (§3.7.5)."""
    rows = MapItem.objects.filter(map_id=map_id, kind=MapItem.Kind.TOKEN).values_list(
        "pk", "x", "y", "w", "visible_to_players"
    )
    return [(str(pk), float(x), float(y), max(1, int(w)), vis) for pk, x, y, w, vis in rows]


def affected(params: dict, tokens, overrides: dict | None = None) -> list[str]:
    """Atingidos pela geometria e, por cima, o ajuste manual do mestre (RF-064)."""
    shape = shape_of(params)
    mode = params.get("cover_mode", "center")
    hit = {pk for pk, x, y, side, _ in tokens if token_hit(shape, x, y, side, mode)}
    if overrides:
        existing = {pk for pk, *_ in tokens}
        hit -= set(overrides.get("remove", []))
        hit |= set(overrides.get("add", [])) & existing
    return sorted(hit)


# --- Carga e autorização -------------------------------------------------------------------------


def live_q(now=None) -> Q:
    """Áreas ainda valendo: o filtro de expiração vale também na leitura (§5.6)."""
    now = now or timezone.now()
    return (
        Q(status=AreaEffect.Status.ACTIVE) & (Q(expires_at__isnull=True) | Q(expires_at__gt=now))
    ) | (Q(status=AreaEffect.Status.PREVIEW) & Q(updated_at__gt=now - PREVIEW_ABANDON))


def _active_map(member: TableMember, map_id=None) -> Map:
    try:
        active = Map.objects.get(table_id=member.table_id, is_active=True)
    except Map.DoesNotExist:
        raise BoardError("map_not_found", "A mesa não tem mapa ativo.") from None
    if map_id is not None and str(map_id) != str(active.pk):
        raise BoardError("map_not_found", "Áreas só podem ser criadas no mapa ativo.")
    return active


def load_area(member: TableMember, area_id, *, for_update=True) -> AreaEffect:
    qs = AreaEffect.objects.select_related("map")
    if for_update:
        qs = qs.select_for_update(of=("self",))
    try:
        area = qs.filter(live_q()).get(
            pk=area_id, map__table_id=member.table_id, map__is_active=True
        )
    except (AreaEffect.DoesNotExist, ValueError):
        raise BoardError("area_not_found", "Área não encontrada.") from None
    return area


def _require_edit(member: TableMember, area: AreaEffect) -> None:
    if not permissions.can_edit_area(member, area):
        raise BoardError("forbidden", "Só quem criou a área ou o mestre pode alterá-la.")


def _check_version(area: AreaEffect, member: TableMember, base_version) -> None:
    if base_version is not None and base_version != area.version:
        raise BoardError(
            "stale_version",
            "A área mudou enquanto você mexia nela.",
            detail={"current": serialize_area(area, member)},
        )


def _caster(member: TableMember, active_map: Map, caster_id) -> MapItem | None:
    if caster_id in (None, ""):
        if not member.is_dm:
            raise BoardError("forbidden", "Escolha um token seu como lançador da magia.")
        return None
    try:
        token = MapItem.objects.get(pk=caster_id, map=active_map, kind=MapItem.Kind.TOKEN)
    except (MapItem.DoesNotExist, ValueError):
        raise BoardError("item_not_found", "Token lançador não encontrado.") from None
    if not permissions.can_view_item(member, token):
        raise BoardError("item_not_found", "Token lançador não encontrado.")
    if not member.is_dm and not permissions.controls_item(member, token):
        raise BoardError("forbidden", "O lançador precisa ser um token que você controla.")
    return token


def _save(area: AreaEffect, member: TableMember) -> tuple[AreaEffect, int]:
    area.version += 1
    area.save()
    seq = bump_seq(member.table_id)
    realtime.notify_area(member.table_id, area.pk, seq)
    return area, seq


# --- Operações -----------------------------------------------------------------------------------


@transaction.atomic
def create_area(member: TableMember, data: dict) -> tuple[AreaEffect, int]:
    """Cria em `preview` (§3.7.6). Jogador só com o próprio token como lançador (§3.7.7)."""
    if not permissions.can_create_area(member):
        raise BoardError("forbidden", "Sem acesso a esta mesa.")
    lock_table(member.table_id)
    active_map = _active_map(member, data.get("map_id"))
    caster = _caster(member, active_map, data.get("caster_token_id"))
    params = clean_params(data, active_map)

    live = AreaEffect.objects.filter(live_q(), map=active_map)
    if live.count() >= MAX_AREAS_PER_MAP:
        raise BoardError("limit_reached", f"Limite de {MAX_AREAS_PER_MAP} áreas por mapa.")
    if not member.is_dm:
        mine = live.filter(created_by=member)
        if mine.count() >= MAX_AREAS_PER_PLAYER:
            raise BoardError(
                "limit_reached", f"Você já tem {MAX_AREAS_PER_PLAYER} áreas. Remova uma antes."
            )
        if mine.filter(status=AreaEffect.Status.PREVIEW).count() >= MAX_PREVIEWS_PER_PLAYER:
            raise BoardError("limit_reached", "Confirme ou cancele a área que está posicionando.")

    area = AreaEffect(map=active_map, created_by=member, caster_token=caster, version=0)
    for key, value in params.items():
        setattr(area, key, value)
    area.affected_token_ids = affected(params, map_tokens(active_map.pk))
    return _save(area, member)


def preview_payload(member: TableMember, area: AreaEffect, changes: dict, tokens) -> dict:
    """Novo posicionamento de uma área em `preview`, sem gravar (§7.3.1). Devolve os parâmetros
    limpos e os atingidos calculados com `tokens` (ver map_tokens)."""
    _require_edit(member, area)
    if area.status != AreaEffect.Status.PREVIEW:
        raise BoardError("invalid_value", "A área já foi confirmada.")
    unknown = set(changes) - EDITABLE
    if unknown:
        raise BoardError("invalid_value", f"Campo não editável: {', '.join(sorted(unknown))}.")
    params = clean_params(changes, area.map, base=params_of(area))
    return {"params": params, "affected": affected(params, tokens)}


@transaction.atomic
def persist_preview(member: TableMember, area_id, params: dict) -> None:
    """Grava a posição atual do `preview` (sem `seq` nem `version`): mantém o snapshot de quem
    chega atualizado e marca a área como viva (abandono = 30 s sem gravação)."""
    area = load_area(member, area_id)
    _require_edit(member, area)
    if area.status != AreaEffect.Status.PREVIEW:
        return
    for key, value in params.items():
        setattr(area, key, value)
    area.affected_token_ids = affected(params, map_tokens(area.map_id))
    area.save()


@transaction.atomic
def update_area(
    member: TableMember, area_id, base_version, changes: dict
) -> tuple[AreaEffect, int]:
    """Alteração persistente (área confirmada): recalcula os atingidos e leva `seq`."""
    lock_table(member.table_id)
    area = load_area(member, area_id)
    _require_edit(member, area)
    _check_version(area, member, base_version)
    unknown = set(changes) - EDITABLE
    if unknown:
        raise BoardError("invalid_value", f"Campo não editável: {', '.join(sorted(unknown))}.")
    params = clean_params(changes, area.map, base=params_of(area))
    for key, value in params.items():
        setattr(area, key, value)
    if set(changes) & set(GEOMETRY_FIELDS) or area.status == AreaEffect.Status.PREVIEW:
        area.affected_token_ids = affected(params, map_tokens(area.map_id), area.manual_overrides)
    return _save(area, member)


@transaction.atomic
def confirm_area(
    member: TableMember, area_id, ttl_seconds, changes: dict | None = None
) -> tuple[AreaEffect, int]:
    """Confirma: congela a lista de atingidos e fixa a duração (RF-062)."""
    if ttl_seconds not in TTL_CHOICES or isinstance(ttl_seconds, bool):
        raise BoardError("invalid_value", "Duração inválida (30 s, 2 min, 10 min ou até remover).")
    lock_table(member.table_id)
    area = load_area(member, area_id)
    _require_edit(member, area)
    if area.status != AreaEffect.Status.PREVIEW:
        raise BoardError("invalid_value", "A área já foi confirmada.")
    params = clean_params(changes or {}, area.map, base=params_of(area))
    for key, value in params.items():
        setattr(area, key, value)
    area.affected_token_ids = affected(params, map_tokens(area.map_id))
    area.status = AreaEffect.Status.ACTIVE
    area.expires_at = (
        None if ttl_seconds is None else timezone.now() + timedelta(seconds=ttl_seconds)
    )
    return _save(area, member)


@transaction.atomic
def recalculate_area(member: TableMember, area_id) -> tuple[AreaEffect, int]:
    lock_table(member.table_id)
    area = load_area(member, area_id)
    _require_edit(member, area)
    area.affected_token_ids = affected(
        params_of(area), map_tokens(area.map_id), area.manual_overrides
    )
    return _save(area, member)


@transaction.atomic
def override_token(member: TableMember, area_id, token_id, hit) -> tuple[AreaEffect, int]:
    """Mestre inclui (`hit=True`), exclui (`False`) ou devolve à regra (`None`) um token na
    lista de atingidos de uma área confirmada (RF-064). Vale também nos recálculos seguintes."""
    if not member.is_dm:
        raise BoardError("forbidden", "Apenas o mestre ajusta os atingidos.")
    if hit not in (True, False, None):
        raise BoardError("invalid_value", "hit deve ser true, false ou null.")
    lock_table(member.table_id)
    area = load_area(member, area_id)
    if area.status != AreaEffect.Status.ACTIVE:
        raise BoardError("invalid_value", "Confirme a área antes de ajustar os atingidos.")
    token_id = str(token_id)
    tokens = map_tokens(area.map_id)
    token = next((t for t in tokens if t[0] == token_id), None)
    if token is None:
        raise BoardError("item_not_found", "Token não encontrado.")
    overrides = {
        key: [i for i in area.manual_overrides.get(key, []) if i != token_id]
        for key in ("add", "remove")
    }
    if hit is True:
        overrides["add"].append(token_id)
    elif hit is False:
        overrides["remove"].append(token_id)
    area.manual_overrides = {k: v for k, v in overrides.items() if v}
    ids = set(area.affected_token_ids)
    if hit is None:  # volta à regra, só para este token (o resto da lista continua congelado)
        _pk, x, y, side, _vis = token
        rule = token_hit(shape_of(params_of(area)), x, y, side, area.cover_mode)
        ids = ids | {token_id} if rule else ids - {token_id}
    else:
        ids = ids | {token_id} if hit else ids - {token_id}
    area.affected_token_ids = sorted(ids)
    return _save(area, member)


@transaction.atomic
def remove_area(member: TableMember, area_id, reason: str = "manual") -> int:
    lock_table(member.table_id)
    area = load_area(member, area_id)
    _require_edit(member, area)
    pk = area.pk
    area.delete()
    seq = bump_seq(member.table_id)
    realtime.notify_area_removed(member.table_id, pk, reason, seq)
    return seq


@transaction.atomic
def expire_areas(table_id) -> bool:
    """Remove áreas vencidas e *previews* abandonados da mesa. Idempotente: com vários processos,
    a trava da mesa garante que cada área sai uma vez só. Devolve se ainda restam áreas."""
    now = timezone.now()
    lock_table(table_id)
    base = AreaEffect.objects.filter(map__table_id=table_id)
    expired = list(
        base.filter(
            Q(status=AreaEffect.Status.ACTIVE, expires_at__lte=now)
            | Q(status=AreaEffect.Status.PREVIEW, updated_at__lte=now - PREVIEW_ABANDON)
        ).values_list("pk", "status")
    )
    for pk, status in expired:
        AreaEffect.objects.filter(pk=pk).delete()
        reason = "expired" if status == AreaEffect.Status.ACTIVE else "abandoned"
        realtime.notify_area_removed(table_id, pk, reason, bump_seq(table_id))
    return base.exists()


@transaction.atomic
def abandon_previews(member: TableMember, area_ids) -> None:
    """O criador desconectou: os *previews* dele saem (§3.7.6)."""
    if not area_ids:
        return
    lock_table(member.table_id)
    stale = AreaEffect.objects.filter(
        pk__in=list(area_ids), created_by=member, status=AreaEffect.Status.PREVIEW
    ).values_list("pk", flat=True)
    for pk in list(stale):
        AreaEffect.objects.filter(pk=pk).delete()
        realtime.notify_area_removed(member.table_id, pk, "abandoned", bump_seq(member.table_id))


def forget_token(map_id, token_id) -> None:
    """Token excluído: sai das listas de atingidos (o lançador vira nulo pelo SET_NULL)."""
    token_id = str(token_id)
    for area in AreaEffect.objects.filter(map_id=map_id):
        overrides = {
            k: [i for i in v if i != token_id] for k, v in (area.manual_overrides or {}).items()
        }
        overrides = {k: v for k, v in overrides.items() if v}
        if token_id in area.affected_token_ids or overrides != area.manual_overrides:
            area.affected_token_ids = [i for i in area.affected_token_ids if i != token_id]
            area.manual_overrides = overrides
            area.save(update_fields=["affected_token_ids", "manual_overrides"])


# --- Serialização --------------------------------------------------------------------------------


def _num(value) -> float | int:
    number = float(value)
    return int(number) if number.is_integer() else number


def visible_token_ids(map_id) -> set[str]:
    return {
        str(pk)
        for pk in MapItem.objects.filter(
            map_id=map_id, kind=MapItem.Kind.TOKEN, visible_to_players=True
        ).values_list("pk", flat=True)
    }


def filter_affected(ids, member: TableMember, visible: set[str] | None) -> list[str]:
    """Jogador nunca recebe id de token oculto (§3.7.5)."""
    if member.is_dm or visible is None:
        return list(ids)
    return [i for i in ids if i in visible]


def serialize_params(params: dict) -> dict:
    return {
        "shape": params["shape"],
        "origin": {"x": _num(params["origin_x"]), "y": _num(params["origin_y"])},
        "direction_deg": params["direction_deg"],
        "size": params["size"],
        "width": params.get("width"),
        "height": params.get("height"),
        "label": params.get("label", ""),
        "color": params.get("color", DEFAULT_COLOR),
        "cover_mode": params.get("cover_mode", "center"),
    }


def serialize_area(area: AreaEffect, member: TableMember, visible: set[str] | None = None) -> dict:
    if visible is None and not member.is_dm:
        visible = visible_token_ids(area.map_id)
    return {
        "id": str(area.pk),
        "map_id": str(area.map_id),
        **serialize_params(params_of(area)),
        "status": area.status,
        "affected_token_ids": filter_affected(area.affected_token_ids, member, visible),
        "manual": {  # ajustes do mestre, marcados como "manual" na interface (RF-064)
            key: filter_affected((area.manual_overrides or {}).get(key, []), member, visible)
            for key in ("add", "remove")
        },
        "caster_token_id": str(area.caster_token_id) if area.caster_token_id else None,
        "created_by": str(area.created_by_id),
        "expires_at": area.expires_at.isoformat().replace("+00:00", "Z")
        if area.expires_at
        else None,
        "version": area.version,
        "can_edit": permissions.can_edit_area(member, area),
    }
