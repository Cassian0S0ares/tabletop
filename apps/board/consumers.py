"""WebSocket da mesa (§7 da especificação).

O servidor empurra o estado: um `state.snapshot` ao conectar (e quando o cliente pede), depois
os eventos persistentes, cada um com o `seq` da mesa, para o cliente detectar lacunas.

Comandos aceitos pelo WebSocket (os demais seguem pela API HTTP, com as mesmas regras):
  ping, sync.request, item.grab, item.drag, item.release, item.move,
  area.create, area.update, area.confirm, area.recalculate, area.remove (consumer_areas.py),
  draw.live, draw.add, draw.clear

Envelope do cliente: {"v": 1, "type": "...", "id": "<uuid do comando>", "payload": {...}}.
Respostas: {"type": "ack" | "error", "reply_to": id, "payload": {...}}.
"""

import asyncio
import json
import math
import time
import uuid

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.core.cache import cache

from apps.tables.models import TableMember
from apps.tables.services import get_active_member

from . import drawings, leases, permissions, presence
from .consumer_areas import AreaCommandsMixin, InvalidArea
from .models import Map, MapItem
from .realtime import group_name
from .services import items as item_services
from .services.errors import BoardError
from .services.snapshot import build_snapshot, serialize_item, serialize_map

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 8 * 1024
RATE_MAX_PER_SECOND = 60  # acima disso a conexão é fechada com 4429
DRAG_MIN_INTERVAL = 1 / 30  # arrasto acima de 30/s por item é descartado (RNF-P04)
LEASE_CHECK_SECONDS = 2.0  # durante o arrasto, permissão e *lease* são reconferidos a cada 2 s
IDLE_TIMEOUT = 60  # sem nenhuma mensagem (o cliente pinga a cada 25 s): fecha com 4408
IDLE_CHECK_EVERY = 15
COMMAND_TTL = 300  # idempotência: resposta de cada `id` guardada por 5 min (RNF-R03)

# Códigos internos dos serviços -> códigos do contrato WebSocket (§7.5)
WS_CODES = {"not_found": "item_not_found", "invalid_value": "invalid_message"}


Invalid = InvalidArea  # mensagem fora do esquema


def _item_id(payload) -> str:
    try:
        return str(uuid.UUID(str(payload["item_id"])))
    except (KeyError, TypeError, ValueError):
        raise Invalid("item_id inválido.") from None


def _coord(payload, key) -> float:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise Invalid(f"{key} inválido.")
    if not math.isfinite(value) or abs(value) >= 1000:
        raise Invalid(f"{key} inválido.")
    return float(value)


class BoardConsumer(AreaCommandsMixin, AsyncJsonWebsocketConsumer):
    group = None
    is_dm = False

    # --- Ciclo de vida -------------------------------------------------------------------------

    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated:
            return await self.close(code=4401)
        self.table_id = str(self.scope["url_route"]["kwargs"]["table_id"])
        member = await self._member()
        if member is None:
            return await self.close(code=4404)  # quem não participa não descobre se a mesa existe
        self.member_id = str(member.pk)
        self.is_dm = member.is_dm
        self._leases = {}  # item_id -> {"checked": instante, "visible": bool}
        self._last_drag = {}  # item_id -> instante do último arrasto repassado
        self._rate = [time.monotonic(), 0]
        self._last_seen = time.monotonic()
        self.group = group_name(self.table_id)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        online = await database_sync_to_async(presence.connect)(
            self.table_id, self.member_id, self.channel_name
        )
        self._watchdog = asyncio.create_task(self._idle_watchdog())
        self._init_areas(has_areas=False)
        if not await self._send_snapshot():
            return
        await self._broadcast({"type": "presence.update", "payload": {"online": online}})

    async def disconnect(self, code):
        if not self.group:
            return
        group, self.group = self.group, None
        if getattr(self, "_watchdog", None):
            self._watchdog.cancel()
        await self._close_areas()  # previews de quem saiu são removidos (§3.7.6)
        for item_id in list(self._leases):  # arrasto em curso se perde (§7.4, reconexão 6)
            await self._drop_lease(item_id, group=group)
        await self.channel_layer.group_discard(group, self.channel_name)
        online = await database_sync_to_async(presence.disconnect)(self.table_id, self.channel_name)
        await self._broadcast(
            {"type": "presence.update", "payload": {"online": online}}, group=group
        )

    async def _idle_watchdog(self):
        while True:
            await asyncio.sleep(IDLE_CHECK_EVERY)
            if time.monotonic() - self._last_seen > IDLE_TIMEOUT:
                await self.close(code=4408)
                return

    # --- Entrada ---------------------------------------------------------------------------------

    async def receive(self, text_data=None, bytes_data=None, **kwargs):
        if not self.group:
            return
        now = time.monotonic()
        self._last_seen = now
        if now - self._rate[0] >= 1:
            self._rate = [now, 0]
        self._rate[1] += 1
        if self._rate[1] > RATE_MAX_PER_SECOND:
            return await self.close(code=4429)
        if text_data is None or len(text_data) > MAX_MESSAGE_BYTES:
            return await self._error(None, "invalid_message", "Mensagem inválida ou grande demais.")
        try:
            content = json.loads(text_data)
        except ValueError:
            return await self._error(None, "invalid_message", "JSON inválido.")
        if not isinstance(content, dict):
            return await self._error(None, "invalid_message", "Esperava um objeto JSON.")
        await self._dispatch(content)

    async def _dispatch(self, content):
        cmd_id = content.get("id")
        if not (isinstance(cmd_id, str) and 0 < len(cmd_id) <= 64):
            cmd_id = None
        if content.get("v", PROTOCOL_VERSION) != PROTOCOL_VERSION:
            return await self._error(cmd_id, "unsupported_version", "Versão de protocolo.")
        payload = content.get("payload")
        if payload is None:
            payload = {}
        handler = {
            "ping": self._on_ping,
            "sync.request": self._on_sync,
            "item.grab": self._on_grab,
            "item.drag": self._on_drag,
            "item.release": self._on_release,
            "item.move": self._on_move,
            "draw.live": self._on_draw_live,
            "draw.add": self._on_draw_add,
            "draw.clear": self._on_draw_clear,
            **self._area_handlers(),
        }.get(content.get("type"))
        if handler is None or not isinstance(payload, dict):
            return await self._error(cmd_id, "invalid_message", "Mensagem desconhecida.")
        try:
            await handler(cmd_id, payload)
        except Invalid as exc:
            await self._error(cmd_id, "invalid_message", str(exc))

    async def _on_ping(self, cmd_id, payload):
        await self.send_json({"type": "pong"})
        await database_sync_to_async(presence.touch)(self.channel_name)

    async def _on_sync(self, cmd_id, payload):
        await self._send_snapshot()

    async def _on_grab(self, cmd_id, payload):
        """Pede o *lease* de arrasto (C1: o primeiro vence; C2: o mestre toma)."""
        item_id = _item_id(payload)
        result = await self._grab(item_id)
        if isinstance(result, BoardError):
            return await self._error(cmd_id, result.code, result.message, result.detail)
        visible, previous = result
        self._leases[item_id] = {"checked": time.monotonic(), "visible": visible}
        await self._ack(cmd_id, {"item_id": item_id})
        message = {"type": "item.grabbed", "payload": {"item_id": item_id, "by": self.member_id}}
        if previous:
            message["payload"]["taken_from"] = previous
        await self._broadcast(message, visible=visible, exclude_self=True)

    async def _on_drag(self, cmd_id, payload):
        """Posição provisória: não vai ao banco, só é repassada aos demais (efêmera, sem `seq`)."""
        item_id = _item_id(payload)
        x, y = _coord(payload, "x"), _coord(payload, "y")
        lease = self._leases.get(item_id)
        if lease is None:
            return  # sem *lease* (perdeu para o mestre ou nunca pediu): descarta em silêncio
        now = time.monotonic()
        if now - self._last_drag.get(item_id, 0) < DRAG_MIN_INTERVAL:
            return
        self._last_drag[item_id] = now
        if now - lease["checked"] > LEASE_CHECK_SECONDS:
            visible = await self._recheck_lease(item_id)
            if visible is None:  # travaram, ocultaram, excluíram ou o mestre tomou o item
                self._leases.pop(item_id, None)
                return
            lease.update(checked=now, visible=visible)
        await self._broadcast(
            {
                "type": "item.dragging",
                "payload": {"item_id": item_id, "x": x, "y": y, "by": self.member_id},
            },
            visible=lease["visible"],
            exclude_self=True,
        )

    async def _on_release(self, cmd_id, payload):
        item_id = _item_id(payload)
        await self._drop_lease(item_id)
        await self._ack(cmd_id, {"item_id": item_id})

    async def _idempotent(self, cmd_id, call):
        """Roda `call` (síncrona, em thread) uma vez por id de comando (C6, RNF-R03): um reenvio
        recebe a mesma resposta guardada, sem reaplicar nada."""
        if cmd_id is not None:
            cached = await database_sync_to_async(cache.get)(self._cmd_key(cmd_id))
            if cached is not None:
                return cached
        try:
            reply = await database_sync_to_async(call)()
        except Exception:  # noqa: BLE001 — nunca vaza detalhes ao cliente
            reply = self._error_body("internal_error", "Falha inesperada. Tente novamente.")
        if cmd_id is not None:
            await database_sync_to_async(cache.set)(self._cmd_key(cmd_id), reply, COMMAND_TTL)
        return reply

    async def _on_move(self, cmd_id, payload):
        """Confirma o movimento: persiste, incrementa `seq` e difunde `item.updated` (§8.3)."""
        item_id = _item_id(payload)
        x, y = _coord(payload, "x"), _coord(payload, "y")
        base_version = payload.get("base_version")
        if isinstance(base_version, bool) or not isinstance(base_version, int):
            raise Invalid("base_version inválida.")
        reply = await self._idempotent(cmd_id, lambda: self._move(item_id, x, y, base_version))
        await self.send_json({**reply, "reply_to": cmd_id})
        lease = self._leases.pop(item_id, None)
        if lease is not None:
            await self._broadcast(
                {"type": "item.released", "payload": {"item_id": item_id, "by": self.member_id}},
                visible=lease["visible"],
            )

    async def _on_draw_live(self, cmd_id, payload):
        """Traço em andamento: só repassado aos demais (efêmero, nada é guardado)."""
        if payload.get("cancel") is True:
            message = {"by": self.member_id, "cancel": True}
        else:
            try:
                stroke = drawings.clean_stroke(payload)
            except drawings.InvalidStroke as exc:
                raise Invalid(str(exc)) from None
            message = {"by": self.member_id, "start": payload.get("start") is True, **stroke}
        await self._broadcast({"type": "draw.live", "payload": message}, exclude_self=True)

    async def _on_draw_add(self, cmd_id, payload):
        """Traço da caneta: guardado no cache do mapa ativo e repassado aos demais (sem `seq`)."""
        try:
            stroke = drawings.clean_stroke(payload)
        except drawings.InvalidStroke as exc:
            raise Invalid(str(exc)) from None
        map_id = await self._active_map_id()
        if map_id is None:
            return await self._error(cmd_id, "forbidden", "Sem mapa ativo.")
        stroke = await database_sync_to_async(drawings.add)(map_id, self.member_id, stroke)
        await self._ack(cmd_id, {"stroke": stroke})
        await self._broadcast(
            {"type": "draw.added", "payload": {"stroke": stroke}}, exclude_self=True
        )

    async def _on_draw_clear(self, cmd_id, payload):
        """Mestre com `all`: apaga todos os traços; senão, só os meus."""
        everything = payload.get("all") is True
        if everything and not self.is_dm:
            return await self._error(cmd_id, "forbidden", "Só o mestre apaga todos os desenhos.")
        map_id = await self._active_map_id()
        if map_id is None:
            return await self._error(cmd_id, "forbidden", "Sem mapa ativo.")
        by = None if everything else self.member_id
        await database_sync_to_async(drawings.clear)(map_id, by)
        await self._ack(cmd_id, {})
        await self._broadcast({"type": "draw.cleared", "payload": {"by": by}})

    def _cmd_key(self, cmd_id):
        return f"cmd:{self.member_id}:{cmd_id}"

    # --- Acesso ao banco (em thread) -------------------------------------------------------------

    @database_sync_to_async
    def _member(self):
        return get_active_member(self.scope["user"], self.table_id)

    def _movable_item(self, member, item_id):
        item = (
            MapItem.objects.select_related("map")
            .filter(pk=item_id, map__table_id=self.table_id, map__is_active=True)
            .first()
        )
        if item is None or not permissions.can_view_item(member, item):
            raise BoardError("item_not_found", "Item não encontrado.")
        if not permissions.can_move_item(member, item):
            raise BoardError("forbidden", "Você não pode mover este item.")
        return item

    @database_sync_to_async
    def _grab(self, item_id):
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            return BoardError("forbidden", "Sem acesso a esta mesa.")
        try:
            item = self._movable_item(member, item_id)
        except BoardError as exc:
            return exc
        ok, other = leases.grab(self.table_id, item_id, member.pk, force=member.is_dm)
        if not ok:
            holder = TableMember.objects.select_related("user").filter(pk=other).first()
            name = holder.user.display_name if holder else "Outra pessoa"
            return BoardError(
                "item_locked",
                f"{name} está movendo este item.",
                detail={"by": other, "by_name": name},
            )
        return item.visible_to_players, other

    @database_sync_to_async
    def _recheck_lease(self, item_id):
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            return None
        try:
            item = self._movable_item(member, item_id)
        except BoardError:
            return None
        if not leases.renew(self.table_id, item_id, member.pk):
            return None
        return item.visible_to_players

    def _move(self, item_id, x, y, base_version):
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            return self._error_body("forbidden", "Sem acesso a esta mesa.")
        try:
            item, seq = item_services.move_item(member, item_id, x, y, base_version)
        except BoardError as exc:
            return self._error_body(WS_CODES.get(exc.code, exc.code), exc.message, exc.detail)
        item = MapItem.objects.select_related("asset").prefetch_related("controls").get(pk=item.pk)
        return {"type": "ack", "payload": {"seq": seq, "item": serialize_item(item, member)}}

    @database_sync_to_async
    def _active_map_id(self):
        if get_active_member(self.scope["user"], self.table_id) is None:
            return None
        return (
            Map.objects.filter(table_id=self.table_id, is_active=True)
            .values_list("pk", flat=True)
            .first()
        )

    @database_sync_to_async
    def _snapshot(self):
        member = get_active_member(self.scope["user"], self.table_id)
        return None if member is None else build_snapshot(member)

    @database_sync_to_async
    def _item_payload(self, item_id):
        # Reautoriza a cada evento: quem saiu da mesa ou não vê o item não recebe nada.
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            return "gone"
        item = (
            MapItem.objects.select_related("map", "asset")
            .prefetch_related("controls")
            .filter(pk=item_id, map__table_id=self.table_id, map__is_active=True)
            .first()
        )
        if item is None or not permissions.can_view_item(member, item):
            return None
        return {"item": serialize_item(item, member), "map": serialize_map(item.map)}

    @database_sync_to_async
    def _members_payload(self):
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            return None
        online = set(presence.online_member_ids(self.table_id))
        members = TableMember.objects.select_related("user").filter(
            table_id=self.table_id, status=TableMember.Status.ACTIVE
        )
        return [
            {
                "id": str(m.pk),
                "display_name": m.user.display_name,
                "role": m.role,
                "online": str(m.pk) in online,
            }
            for m in members
        ]

    # --- Saída ---------------------------------------------------------------------------------

    async def _send_snapshot(self):
        snapshot = await self._snapshot()
        if snapshot is None:
            await self.close(code=4403)
            return False
        if snapshot["areas"]:
            self._has_areas = True
        await self.send_json(
            {"type": "state.snapshot", "seq": snapshot["seq"], "payload": snapshot}
        )
        return True

    async def _drop_lease(self, item_id, group=None):
        lease = self._leases.pop(item_id, None)
        await database_sync_to_async(leases.release)(self.table_id, item_id, self.member_id)
        if lease is not None:
            await self._broadcast(
                {"type": "item.released", "payload": {"item_id": item_id, "by": self.member_id}},
                visible=lease["visible"],
                group=group,
            )

    async def _broadcast(self, message, *, visible=True, exclude_self=False, group=None):
        """Evento efêmero (sem `seq`) para a mesa. `visible=False`: só o mestre recebe."""
        await self.channel_layer.group_send(
            group or self.group,
            {
                "type": "board.ephemeral",
                "message": message,
                "visible": visible,
                "exclude": self.channel_name if exclude_self else None,
            },
        )

    @staticmethod
    def _error_body(code, message, detail=None):
        return {
            "type": "error",
            "payload": {"code": code, "message": message, "detail": detail or {}},
        }

    async def _error(self, cmd_id, code, message, detail=None):
        await self.send_json({**self._error_body(code, message, detail), "reply_to": cmd_id})

    async def _ack(self, cmd_id, payload):
        await self.send_json({"type": "ack", "reply_to": cmd_id, "payload": payload})

    # --- Eventos do grupo ----------------------------------------------------------------------

    async def board_ephemeral(self, event):
        if event["exclude"] == self.channel_name:
            return  # quem arrasta já vê o próprio movimento
        if not event["visible"] and not self.is_dm:
            return  # item oculto: jogadores não recebem nem o movimento
        if not self.is_dm and event.get("player_message"):
            return await self.send_json(event["player_message"])  # sem tokens ocultos
        await self.send_json(event["message"])

    async def board_event(self, event):
        data = event["data"]
        kind, seq = data["kind"], data.get("seq")
        if kind == "item":
            payload = await self._item_payload(data["id"])
            if payload == "gone":
                return await self.close(code=4403)
            if payload is None:  # excluído ou oculto para mim: some da tela, mas o `seq` chega
                message = {"type": "item.deleted", "seq": seq, "payload": {"item_id": data["id"]}}
            else:
                message = {"type": "item.updated", "seq": seq, "payload": payload}
            await self.send_json(message)
        elif kind == "removed":
            self._leases.pop(data["id"], None)
            await self.send_json(
                {"type": "item.deleted", "seq": seq, "payload": {"item_id": data["id"]}}
            )
        elif kind == "reload":
            await self._send_snapshot()
        elif kind == "members":
            members = await self._members_payload()
            if members is None:  # fui removido ou banido
                return await self.close(code=4403)
            await self.send_json(
                {"type": "members.updated", "seq": seq, "payload": {"members": members}}
            )
        elif kind in ("area", "area_removed"):
            await self._area_event(data)
        elif kind == "closed":
            await self.send_json({"type": "table.closed", "payload": {}})
            await self.close(code=4404)
