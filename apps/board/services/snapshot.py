"""Serialização do estado da mesa para cada papel (§7.3.2 da especificação).

O servidor monta o que cada papel PODE ver: jogadores nunca recebem itens ocultos nem a lista de
controladores de itens alheios (RNF-S09).
"""

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from apps.tables.models import Table, TableMember

from .. import conditions, drawings, permissions, presence
from ..models import AreaEffect, Asset, Map, MapItem


def _num(value) -> float | int:
    number = float(value)
    return int(number) if number.is_integer() else number


def asset_url(asset: Asset | None) -> str | None:
    return reverse("board:media", args=[asset.pk]) if asset else None


def serialize_item(item: MapItem, member: TableMember, controller_ids: set | None = None) -> dict:
    if controller_ids is None:
        controller_ids = {c.member_id for c in item.controls.all()}
    ids = {str(i) for i in controller_ids}
    data = {
        "id": str(item.pk),
        "kind": item.kind,
        "name": item.name,
        "x": _num(item.x),
        "y": _num(item.y),
        "w": _num(item.w),
        "h": _num(item.h),
        "rotation": item.rotation,
        "z": item.z,
        "asset_id": str(item.asset_id) if item.asset_id else None,
        "asset_url": asset_url(item.asset) if item.asset_id else None,
        "asset_type": item.asset.content_type if item.asset_id else None,
        "color": item.color,
        "locked": item.locked,
        "conditions": item.conditions or [],
        "version": item.version,
        # Conveniência para a interface; o servidor revalida em toda ação.
        "can_move": permissions.can_move_item(member, item, controller_ids),
        "can_adjust": permissions.can_adjust_item(member, item),
        "can_set_image": permissions.can_set_item_image(member, item, controller_ids),
        "can_set_conditions": permissions.can_set_conditions(member, item, controller_ids),
    }
    if member.is_dm:
        data["visible_to_players"] = item.visible_to_players
        data["controller_ids"] = sorted(ids)
    else:
        data["controller_ids"] = [str(member.pk)] if str(member.pk) in ids else []
    return data


def serialize_asset(asset: Asset, member: TableMember) -> dict:
    return {
        "id": str(asset.pk),
        "url": asset_url(asset),
        "width_px": asset.width_px,
        "height_px": asset.height_px,
        "uploaded_by": str(asset.uploaded_by_id),
        "secret": asset.is_secret,
        "content_type": asset.content_type,
        "mine": asset.uploaded_by_id == member.pk,
        "can_delete": permissions.can_delete_asset(member, asset),
    }


def serialize_map(m: Map) -> dict:
    return {
        "id": str(m.pk),
        "name": m.name,
        "cols": m.cols,
        "rows": m.rows,
        "is_active": m.is_active,
    }


def _areas(active_map, member: TableMember) -> list[dict]:
    if active_map is None:
        return []
    from .areas import live_q, serialize_area, visible_token_ids

    visible = None if member.is_dm else visible_token_ids(active_map.pk)
    qs = AreaEffect.objects.filter(live_q(), map=active_map)
    return [serialize_area(a, member, visible) for a in qs]


def build_snapshot(member: TableMember) -> dict:
    # O `seq` é lido ANTES do estado: um evento que chegue depois com `seq` maior pode repetir
    # algo que o snapshot já mostra (inofensivo: o cliente relê o item), mas nunca se perde.
    table = Table.objects.get(pk=member.table_id)
    online = set(presence.online_member_ids(table.pk))
    members = table.members.select_related("user").filter(status=TableMember.Status.ACTIVE)
    active_map = Map.objects.filter(table=table, is_active=True).first()
    items = []
    if active_map is not None:
        qs = active_map.items.select_related("asset").prefetch_related("controls")
        if not member.is_dm:
            qs = qs.filter(visible_to_players=True)
        items = [serialize_item(i, member) for i in qs]
    snapshot = {
        "table": {"id": str(table.pk), "name": table.name},
        "me": {"member_id": str(member.pk), "role": member.role},
        "members": [
            {
                "id": str(m.pk),
                "display_name": m.user.display_name,
                "role": m.role,
                "online": str(m.pk) in online,
            }
            for m in members
        ],
        "map": serialize_map(active_map) if active_map else None,
        "items": items,
        "assets": [
            serialize_asset(a, member)
            for a in Asset.objects.filter(table=table).select_related("uploaded_by")
            if not a.is_secret or permissions.can_view_asset(member, a)
        ],
        "areas": _areas(active_map, member),
        "drawings": drawings.strokes(active_map.pk) if active_map else [],
        "config": {
            "px_per_square": settings.BOARD_PX_PER_SQUARE,
            "conditions": conditions.catalog_payload(),
        },
        "seq": table.seq,
        "server_time": timezone.now().isoformat().replace("+00:00", "Z"),
    }
    if member.is_dm:
        snapshot["maps"] = [serialize_map(m) for m in Map.objects.filter(table=table)]
    return snapshot
