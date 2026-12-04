"""API HTTP JSON do tabuleiro.

Cada view recebe o `member` já resolvido a partir da sessão (nunca de dados do cliente). Quem
não participa da mesa recebe 404. As regras vivem em `services/`; aqui só se traduz HTTP.
Na Fase 3 as mutações também passam a ser difundidas por WebSocket.
"""

import json
from functools import wraps

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from apps.tables.services import get_active_member

from .models import MapItem
from .services import assets, items, maps
from .services.errors import BoardError
from .services.snapshot import (
    build_snapshot,
    serialize_asset,
    serialize_item,
    serialize_map,
)

MAX_BODY = 16 * 1024


def api_view(*methods):
    def decorator(view):
        @wraps(view)
        @require_http_methods(list(methods))
        def wrapper(request, table_id, *args, **kwargs):
            if not request.user.is_authenticated:
                return JsonResponse(
                    {"error": {"code": "unauthenticated", "message": "Faça login."}}, status=401
                )
            member = get_active_member(request.user, table_id)
            if member is None:
                return JsonResponse(
                    {"error": {"code": "not_found", "message": "Mesa não encontrada."}},
                    status=404,
                )
            try:
                return JsonResponse(view(request, member, *args, **kwargs))
            except BoardError as exc:
                return JsonResponse(exc.payload(), status=exc.status)

        return wrapper

    return decorator


def body(request) -> dict:
    if len(request.body) > MAX_BODY:
        raise BoardError("invalid_message", "Corpo da requisição grande demais.", status=413)
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        raise BoardError("invalid_message", "JSON inválido.") from None
    if not isinstance(data, dict):
        raise BoardError("invalid_message", "Esperava um objeto JSON.")
    return data


def _item_response(item, seq, member):
    item = MapItem.objects.select_related("asset").prefetch_related("controls").get(pk=item.pk)
    return {"item": serialize_item(item, member), "seq": seq}


# --- Estado ------------------------------------------------------------------------------------


@api_view("GET")
def state(request, member):
    return build_snapshot(member)


# --- Imagens -----------------------------------------------------------------------------------


@api_view("POST")
def asset_upload(request, member):
    upload = request.FILES.get("file")
    if upload is None:
        raise BoardError("invalid_image", "Nenhum arquivo enviado.")
    asset = assets.upload_asset(member, upload, secret=request.POST.get("secret") == "1")
    return {"asset": serialize_asset(asset, member)}


@api_view("DELETE")
def asset_delete(request, member, asset_id):
    assets.delete_asset(member, asset_id)
    return {"ok": True}


# --- Mapas -------------------------------------------------------------------------------------


@api_view("POST")
def map_create(request, member):
    data = body(request)
    new_map, seq = maps.create_map(
        member,
        data.get("name"),
        data.get("cols", maps.DEFAULT_COLS),
        data.get("rows", maps.DEFAULT_ROWS),
    )
    return {"map": serialize_map(new_map), "seq": seq}


@api_view("PATCH", "DELETE")
def map_detail(request, member, map_id):
    if request.method == "DELETE":
        return {"ok": True, "seq": maps.delete_map(member, map_id)}
    data = body(request)
    target, seq = maps.update_map(
        member, map_id, name=data.get("name"), cols=data.get("cols"), rows=data.get("rows")
    )
    return {"map": serialize_map(target), "seq": seq}


@api_view("POST")
def map_activate(request, member, map_id):
    target, seq = maps.activate_map(member, map_id)
    snapshot = build_snapshot(member)
    snapshot["seq"] = seq
    return {"map": serialize_map(target), "state": snapshot}


# --- Itens -------------------------------------------------------------------------------------


@api_view("POST")
def item_create(request, member):
    item, seq = items.create_item(member, body(request))
    response = _item_response(item, seq, member)
    response["map"] = serialize_map(item.map)  # pode ter crescido (imagem de mapa solta)
    return response


@api_view("PATCH", "DELETE")
def item_detail(request, member, item_id):
    data = body(request)
    if request.method == "DELETE":
        return {"ok": True, "seq": items.delete_item(member, item_id)}
    item, seq = items.update_item(
        member, item_id, data.get("base_version"), data.get("changes") or {}
    )
    response = _item_response(item, seq, member)
    response["map"] = serialize_map(item.map)
    return response


@api_view("POST")
def item_adjust(request, member, item_id):
    data = body(request)
    item, seq = items.adjust_item(
        member, item_id, data.get("base_version"), data.get("changes") or {}
    )
    response = _item_response(item, seq, member)
    response["map"] = serialize_map(item.map)
    return response


@api_view("POST")
def item_move(request, member, item_id):
    data = body(request)
    item, seq = items.move_item(
        member, item_id, data.get("x"), data.get("y"), data.get("base_version")
    )
    return _item_response(item, seq, member)


@api_view("POST")
def item_duplicate(request, member, item_id):
    item, seq = items.duplicate_item(member, item_id)
    return _item_response(item, seq, member)


@api_view("POST")
def item_set_conditions(request, member, item_id):
    data = body(request)
    item, seq = items.set_item_conditions(
        member, item_id, data.get("conditions"), data.get("base_version")
    )
    return _item_response(item, seq, member)


@api_view("POST")
def item_set_image(request, member, item_id):
    data = body(request)
    item, seq = items.set_item_image(
        member, item_id, data.get("asset_id"), data.get("base_version")
    )
    return _item_response(item, seq, member)
